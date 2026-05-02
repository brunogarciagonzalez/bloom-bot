import {
  ChannelType,
  type Client,
  type Guild,
  type GuildTextBasedChannel,
} from 'discord.js';

import { logger } from '../logger.js';
import { getCaptionsStore } from '../storage/captions.js';

const log = logger.child({ component: 'render/auditLog' });

/**
 * Post a single-line audit message into the configured captions channel.
 * Best-effort: if the channel is missing or we can't post, log and move on.
 * The bot's session continues either way — audit log is observability,
 * not a control surface.
 */
export const postAuditLine = async (
  client: Client,
  guild: Guild,
  line: string,
): Promise<void> => {
  try {
    const channel = await resolveCaptionsChannel(client, guild);
    if (!channel) {
      log.warn({ guildId: guild.id }, 'captions channel unavailable for audit log');
      return;
    }
    await channel.send({ content: line, allowedMentions: { parse: [] } });
  } catch (err) {
    log.warn({ err, guildId: guild.id, line }, 'audit log post failed');
  }
};

export const resolveCaptionsChannel = async (
  client: Client,
  guild: Guild,
): Promise<GuildTextBasedChannel | null> => {
  const config = await getCaptionsStore().getConfig(guild.id);
  if (!config) return null;
  const channel = await guild.channels.fetch(config.textChannelId).catch(() => null);
  if (!channel) return null;
  if (channel.type !== ChannelType.GuildText) return null;
  // GuildText is a GuildTextBasedChannel, narrowed.
  void client;
  return channel;
};
