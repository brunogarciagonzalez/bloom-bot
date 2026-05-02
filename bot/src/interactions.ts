import {
  Events,
  type ButtonInteraction,
  type GuildMember,
  type Interaction,
} from 'discord.js';

import {
  handleCaptionsCommand,
  tearDownSession,
} from './commands/captions.js';
import { STOP_BUTTON_ID } from './interactions-shared.js';
import { logger } from './logger.js';
import { getCaptionsStore } from './storage/captions.js';

export { STOP_BUTTON_ID };

const log = logger.child({ component: 'interactions' });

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
        await handleStopButton(interaction);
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

const handleStopButton = async (interaction: ButtonInteraction): Promise<void> => {
  if (!interaction.guild || !interaction.member) {
    await interaction.reply({ content: 'Use this in a server.', ephemeral: true });
    return;
  }
  const member = interaction.member as GuildMember;
  const active = await getCaptionsStore().getActive(interaction.guild.id);
  if (!active) {
    await interaction.reply({
      content: "Captions aren't on right now.",
      ephemeral: true,
    });
    return;
  }
  if (member.voice.channelId !== active.voiceChannelId) {
    await interaction.reply({
      content: `You must be in <#${active.voiceChannelId}> to stop captions.`,
      ephemeral: true,
    });
    return;
  }
  await interaction.deferReply({ ephemeral: true });
  await tearDownSession(interaction.client, interaction.guild, active, {
    actorId: member.id,
    reason: 'button',
  });
  await interaction.editReply('Captions stopped.');
};

// Convenience for app.ts
export const registerInteractionHandler = (
  on: (event: typeof Events.InteractionCreate, handler: typeof handleInteraction) => void,
): void => {
  on(Events.InteractionCreate, handleInteraction);
};
