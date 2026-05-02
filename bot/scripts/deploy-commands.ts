/**
 * Slash-command deploy script. Two modes:
 *
 *   pnpm deploy-commands                # global registration (slow propagation)
 *   pnpm deploy-commands -- --guild=ID  # guild-scoped (instant; for dev)
 *
 * If --guild is omitted but env.GUILD_ID is set, deploys guild-scoped
 * to that guild. Otherwise, global.
 */

import { REST, Routes } from 'discord.js';

import { captionsCommand } from '../src/commands/captions.js';
import { env } from '../src/env.js';
import { logger } from '../src/logger.js';

const log = logger.child({ component: 'deploy-commands' });

const parseGuildArg = (): string | undefined => {
  for (const arg of process.argv.slice(2)) {
    if (arg.startsWith('--guild=')) return arg.slice('--guild='.length);
  }
  return undefined;
};

const main = async (): Promise<void> => {
  const guildId = parseGuildArg() ?? env.GUILD_ID;
  const commands = [captionsCommand.toJSON()];

  const rest = new REST({ version: '10' }).setToken(env.BOT_TOKEN);

  if (guildId) {
    log.info({ guildId, count: commands.length }, 'deploying guild commands');
    await rest.put(Routes.applicationGuildCommands(env.CLIENT_ID, guildId), {
      body: commands,
    });
    log.info({ guildId }, 'guild commands deployed');
  } else {
    log.info({ count: commands.length }, 'deploying global commands');
    await rest.put(Routes.applicationCommands(env.CLIENT_ID), {
      body: commands,
    });
    log.info('global commands deployed (propagation up to ~1 hour)');
  }
};

main().catch((err) => {
  log.fatal({ err }, 'deploy failed');
  process.exit(1);
});
