import { createHmac, timingSafeEqual } from 'node:crypto';

import {
  ChannelType,
  type Client,
} from 'discord.js';
import Fastify, { type FastifyInstance, type FastifyRequest } from 'fastify';
import { z } from 'zod';

import { env } from './env.js';
import { logger } from './logger.js';
import { isTargetKey } from './languages.js';
import { translate } from './mt.js';
import { postCaption } from './render/postCaption.js';
import { getCaptionsStore } from './storage/captions.js';

const log = logger.child({ component: 'server' });

const transcriptSchema = z.object({
  guildId: z.string().min(1),
  voiceChannelId: z.string().min(1),
  userId: z.string().min(1),
  englishText: z.string().min(1).max(8_000),
  capturedAt: z.number().int().nonnegative().optional(),
});

const verifyHmac = (raw: string, providedHex: string | undefined): boolean => {
  if (!providedHex) return false;
  const expected = createHmac('sha256', env.SIDECAR_SHARED_SECRET)
    .update(raw)
    .digest();
  let providedBuf: Buffer;
  try {
    providedBuf = Buffer.from(providedHex, 'hex');
  } catch {
    return false;
  }
  if (providedBuf.length !== expected.length) return false;
  return timingSafeEqual(providedBuf, expected);
};

export const buildServer = (client: Client): FastifyInstance => {
  const app = Fastify({
    logger: false, // we use pino directly via the `logger` module
    bodyLimit: 64 * 1024,
  });

  // Capture the raw body string so we can HMAC-verify it before
  // trusting parsed fields.
  app.addContentTypeParser(
    'application/json',
    { parseAs: 'string' },
    (_req, body, done) => {
      const raw = typeof body === 'string' ? body : body.toString('utf8');
      try {
        const parsed = raw.length === 0 ? {} : (JSON.parse(raw) as unknown);
        done(null, { __raw: raw, parsed });
      } catch (err) {
        done(err as Error, undefined);
      }
    },
  );

  app.get('/healthz', async () => ({ ok: true }));

  app.post('/transcript', async (req: FastifyRequest, reply) => {
    const wrapper = req.body as { __raw?: string; parsed?: unknown } | undefined;
    if (!wrapper || typeof wrapper.__raw !== 'string') {
      return reply.code(400).send({ error: 'invalid body' });
    }

    if (!verifyHmac(wrapper.__raw, req.headers['x-sidecar-auth'] as string | undefined)) {
      return reply.code(401).send({ error: 'bad signature' });
    }

    const parsed = transcriptSchema.safeParse(wrapper.parsed);
    if (!parsed.success) {
      log.warn({ issues: parsed.error.issues }, 'transcript body invalid');
      return reply.code(400).send({ error: 'schema' });
    }
    const body = parsed.data;

    const guild = client.guilds.cache.get(body.guildId)
      ?? (await client.guilds.fetch(body.guildId).catch(() => null));
    if (!guild) {
      log.warn({ guildId: body.guildId }, 'transcript for unknown guild');
      return reply.code(204).send();
    }

    const store = getCaptionsStore();
    const active = await store.getActive(body.guildId);
    if (!active) {
      log.debug({ guildId: body.guildId }, 'transcript dropped: no active session');
      return reply.code(204).send();
    }
    if (active.voiceChannelId !== body.voiceChannelId) {
      log.debug(
        { guildId: body.guildId, expected: active.voiceChannelId, got: body.voiceChannelId },
        'transcript dropped: VC mismatch',
      );
      return reply.code(204).send();
    }
    if (!isTargetKey(active.target)) {
      log.warn({ target: active.target }, 'active session has invalid target');
      return reply.code(204).send();
    }

    const config = await store.getConfig(body.guildId);
    if (!config) {
      log.warn({ guildId: body.guildId }, 'no captions:config — was setup undone?');
      return reply.code(204).send();
    }
    const channel = await guild.channels.fetch(config.textChannelId).catch(() => null);
    if (!channel || channel.type !== ChannelType.GuildText) {
      log.warn({ channelId: config.textChannelId }, 'configured captions channel missing');
      return reply.code(204).send();
    }

    let speaker;
    try {
      speaker = await guild.members.fetch(body.userId);
    } catch (err) {
      log.warn({ err, userId: body.userId }, 'speaker not in guild');
      return reply.code(204).send();
    }

    let translation;
    try {
      translation = await translate({ text: body.englishText, target: active.target });
    } catch (err) {
      log.error({ err, target: active.target }, 'mt translate failed');
      return reply.code(204).send();
    }

    log.info(
      {
        guildId: body.guildId,
        userId: body.userId,
        target: active.target,
        textEn: body.englishText,
        textTarget: translation.translation,
        mtLatencyMs: translation.latencyMs,
      },
      'transcript translated',
    );

    await postCaption({
      channel,
      speaker,
      originalText: body.englishText,
      translatedText: translation.translation,
      target: active.target,
    });

    return reply.code(204).send();
  });

  return app;
};
