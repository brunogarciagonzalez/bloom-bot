import {
  ActionRowBuilder,
  ButtonBuilder,
  ButtonStyle,
  EmbedBuilder,
  type Client,
  type Guild,
  type GuildTextBasedChannel,
  type Message,
} from 'discord.js';

import { STOP_BUTTON_ID } from '../interactions-shared.js';
import { logger } from '../logger.js';
import { TARGETS, type TargetKey } from '../languages.js';

const log = logger.child({ component: 'render/activationMarker' });

const MARKER_TITLE = 'Live captions on';

const buildActivationEmbed = (params: {
  voiceChannelId: string;
  target: TargetKey;
  activatedById: string;
}): EmbedBuilder => {
  const t = TARGETS[params.target];
  return new EmbedBuilder()
    .setTitle(MARKER_TITLE)
    .setColor(t.accentColor)
    .setDescription(
      [
        `Translating English voice in <#${params.voiceChannelId}> to ${t.icon} **${t.displayName}**.`,
        `Started by <@${params.activatedById}>.`,
      ].join('\n'),
    )
    .setFooter({ text: 'Press the button or run /captions off to stop.' });
};

const buildStopRow = (disabled = false): ActionRowBuilder<ButtonBuilder> =>
  new ActionRowBuilder<ButtonBuilder>().addComponents(
    new ButtonBuilder()
      .setCustomId(STOP_BUTTON_ID)
      .setLabel('Stop captions')
      .setStyle(ButtonStyle.Danger)
      .setDisabled(disabled),
  );

export const postActivationMarker = async (
  channel: GuildTextBasedChannel,
  params: {
    voiceChannelId: string;
    target: TargetKey;
    activatedById: string;
  },
): Promise<Message | null> => {
  try {
    return await channel.send({
      embeds: [buildActivationEmbed(params)],
      components: [buildStopRow(false)],
    });
  } catch (err) {
    log.warn({ err, channelId: channel.id }, 'failed to post activation marker');
    return null;
  }
};

export const editMarkerToLanguageSwitched = async (
  client: Client,
  guild: Guild,
  channel: GuildTextBasedChannel,
  markerMessageId: string,
  params: {
    voiceChannelId: string;
    target: TargetKey;
    activatedById: string;
  },
): Promise<void> => {
  try {
    const msg = await channel.messages.fetch(markerMessageId);
    await msg.edit({
      embeds: [buildActivationEmbed(params)],
      components: [buildStopRow(false)],
    });
  } catch (err) {
    log.warn(
      { err, guildId: guild.id, markerMessageId },
      'failed to edit marker for language switch',
    );
  }
  void client;
};

export const editMarkerToStopped = async (
  channel: GuildTextBasedChannel,
  markerMessageId: string,
  params: {
    target: TargetKey;
    stoppedById: string | null;
    reason: 'manual' | 'button' | 'empty-vc';
  },
): Promise<void> => {
  try {
    const msg = await channel.messages.fetch(markerMessageId);
    const t = TARGETS[params.target];
    const stoppedAt = new Date();
    const hh = stoppedAt.getUTCHours().toString().padStart(2, '0');
    const mm = stoppedAt.getUTCMinutes().toString().padStart(2, '0');
    const reasonText =
      params.reason === 'empty-vc'
        ? 'voice channel emptied'
        : params.stoppedById
          ? `by <@${params.stoppedById}>`
          : 'stopped';
    const embed = new EmbedBuilder()
      .setTitle('Live captions ended')
      .setColor(t.accentColor)
      .setDescription(
        `Was translating to ${t.icon} **${t.displayName}**. Ended ${reasonText} at ${hh}:${mm} UTC.`,
      );
    await msg.edit({ embeds: [embed], components: [buildStopRow(true)] });
  } catch (err) {
    log.warn(
      { err, markerMessageId },
      'failed to edit marker to stopped state',
    );
  }
};
