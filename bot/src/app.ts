import { Client, GatewayIntentBits, Partials } from 'discord.js';

import { env } from './env.js';
import { registerInteractionHandler } from './interactions.js';
import { logger } from './logger.js';
import { buildServer } from './server.js';
import { closeCaptionsStore, getCaptionsStore } from './storage/captions.js';
import { registerVoiceStateHandler } from './voiceState.js';

const log = logger.child({ component: 'app' });

const client = new Client({
  intents: [
    GatewayIntentBits.Guilds,
    GatewayIntentBits.GuildVoiceStates,
  ],
  partials: [Partials.Channel, Partials.GuildMember],
});

client.once('ready', (c) => {
  log.info(
    { user: c.user.tag, userId: c.user.id, guilds: c.guilds.cache.size },
    'discord client ready',
  );
});

client.on('error', (err) => log.error({ err }, 'discord client error'));
client.on('shardError', (err, shardId) =>
  log.error({ err, shardId }, 'shard error'),
);

registerInteractionHandler((event, handler) => client.on(event, handler));
registerVoiceStateHandler(client);

// Touch the captions store to bring up the Redis connection at boot
// rather than on first request — surfaces a misconfigured REDIS_URL
// immediately instead of when the first command lands.
getCaptionsStore();

const server = buildServer(client);

const start = async (): Promise<void> => {
  log.info(
    {
      mock: env.BOT_MOCK_PIPELINE,
      ingestPort: env.BOT_INGEST_PORT,
      sttUrl: env.STT_URL,
      mtUrl: env.MT_URL,
      sidecarUrl: env.SIDECAR_BASE_URL,
    },
    'starting',
  );

  await server.listen({ host: '0.0.0.0', port: env.BOT_INGEST_PORT });
  log.info({ port: env.BOT_INGEST_PORT }, 'fastify listening');

  await client.login(env.BOT_TOKEN);
};

start().catch((err) => {
  log.fatal({ err }, 'startup failed');
  process.exit(1);
});

const shutdown = async (signal: string): Promise<void> => {
  log.info({ signal }, 'shutdown requested');
  try {
    await Promise.allSettled([
      server.close(),
      client.destroy(),
      closeCaptionsStore(),
    ]);
  } finally {
    process.exit(0);
  }
};

process.on('SIGTERM', () => void shutdown('SIGTERM'));
process.on('SIGINT', () => void shutdown('SIGINT'));
