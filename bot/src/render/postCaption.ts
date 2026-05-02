import {
  EmbedBuilder,
  type GuildMember,
  type GuildTextBasedChannel,
} from 'discord.js';

import { logger } from '../logger.js';
import { TARGETS, type TargetKey } from '../languages.js';

const log = logger.child({ component: 'render/postCaption' });

const RTL_MARK = '‏';

export type PostCaptionInput = {
  channel: GuildTextBasedChannel;
  speaker: GuildMember;
  originalText: string;
  translatedText: string;
  target: TargetKey;
};

export const postCaption = async (input: PostCaptionInput): Promise<void> => {
  const t = TARGETS[input.target];
  const description =
    t.direction === 'rtl'
      ? `${RTL_MARK}${input.translatedText}`
      : input.translatedText;

  const embed = new EmbedBuilder()
    .setColor(t.accentColor)
    .setAuthor({
      name: input.speaker.displayName,
      iconURL: input.speaker.displayAvatarURL({ size: 64 }),
    })
    .setDescription(description)
    .setFooter({
      text: `${t.icon} ${input.originalText}`,
    });

  try {
    await input.channel.send({
      embeds: [embed],
      allowedMentions: { parse: [] },
    });
  } catch (err) {
    log.warn(
      {
        err,
        channelId: input.channel.id,
        speakerId: input.speaker.id,
        target: input.target,
      },
      'failed to post caption',
    );
  }
};
