import {
  Events,
  type Interaction,
} from 'discord.js';

import {
  handleCaptionsCommand,
} from './commands/captions.js';
import { logger } from './logger.js';

const log = logger.child({ component: 'interactions' });

export const STOP_BUTTON_ID = 'captions:stop';

export const handleInteraction = async (
  interaction: Interaction,
): Promise<void> => {
  try {
    if (interaction.isChatInputCommand()) {
      if (interaction.commandName === 'captions') {
        await handleCaptionsCommand(interaction);
        return;
      }
      log.warn(
        { commandName: interaction.commandName },
        'unhandled slash command',
      );
      await interaction.reply({
        content: `Unknown command: ${interaction.commandName}`,
        ephemeral: true,
      });
      return;
    }

    if (interaction.isButton()) {
      if (interaction.customId === STOP_BUTTON_ID) {
        // chunk 3 wires this to tearDownSession with the same auth check
        // as /captions off (must be in the bot's VC).
        await interaction.reply({
          content: 'Stop button — wire-up pending (chunk 3).',
          ephemeral: true,
        });
        return;
      }
      log.warn({ customId: interaction.customId }, 'unhandled button');
      return;
    }
  } catch (err) {
    log.error({ err }, 'interaction handler crashed');
    if (interaction.isRepliable() && !interaction.replied) {
      await interaction
        .reply({
          content: 'Something went wrong handling that.',
          ephemeral: true,
        })
        .catch(() => undefined);
    }
  }
};

// Convenience for app.ts
export const registerInteractionHandler = (
  on: (event: typeof Events.InteractionCreate, handler: typeof handleInteraction) => void,
): void => {
  on(Events.InteractionCreate, handleInteraction);
};
