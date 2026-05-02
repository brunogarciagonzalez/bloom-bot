import {
  ChannelType,
  Events,
  type Client,
  type VoiceChannel,
  type VoiceState,
} from 'discord.js';

import { tearDownSession } from './commands/captions.js';
import { logger } from './logger.js';
import { getCaptionsStore } from './storage/captions.js';

const log = logger.child({ component: 'voiceState' });

/**
 * When a non-bot member leaves the active VC and that leaves zero
 * non-bot members behind, end the captions session. The bot itself is
 * still in the channel — that's the +1 the count subtraction handles.
 */
export const handleVoiceStateUpdate = async (
  client: Client,
  oldState: VoiceState,
  newState: VoiceState,
): Promise<void> => {
  // Only care when someone actually left a channel.
  const leftChannelId = oldState.channelId;
  if (!leftChannelId) return;
  if (newState.channelId === leftChannelId) return; // joined-mid-mute, not a leave

  // Ignore the bot itself leaving — that's handled by tearDown already.
  if (oldState.member?.user.bot) return;

  const guild = oldState.guild;
  const active = await getCaptionsStore().getActive(guild.id);
  if (!active) return;
  if (active.voiceChannelId !== leftChannelId) return;

  const channel = (await guild.channels
    .fetch(leftChannelId)
    .catch(() => null)) as VoiceChannel | null;
  if (!channel || channel.type !== ChannelType.GuildVoice) return;

  const nonBotCount = channel.members.filter((m) => !m.user.bot).size;
  log.debug(
    { guildId: guild.id, vc: leftChannelId, nonBotCount },
    'voice state update — checking auto-stop',
  );
  if (nonBotCount > 0) return;

  log.info({ guildId: guild.id, vc: leftChannelId }, 'auto-stopping: VC empty');
  await tearDownSession(client, guild, active, {
    actorId: null,
    reason: 'empty-vc',
  });
};

export const registerVoiceStateHandler = (client: Client): void => {
  client.on(Events.VoiceStateUpdate, (oldState, newState) => {
    void handleVoiceStateUpdate(client, oldState, newState).catch((err) => {
      log.error({ err }, 'voiceStateUpdate handler crashed');
    });
  });
};
