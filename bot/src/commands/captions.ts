import {
  ChannelType,
  PermissionFlagsBits,
  SlashCommandBuilder,
  type ChatInputCommandInteraction,
  type Client,
  type Guild,
  type GuildMember,
} from 'discord.js';

import { logger } from '../logger.js';
import {
  TARGETS,
  TARGET_KEYS,
  isTargetKey,
  type TargetKey,
} from '../languages.js';
import {
  editMarkerToLanguageSwitched,
  editMarkerToStopped,
  postActivationMarker,
} from '../render/activationMarker.js';
import {
  postAuditLine,
  resolveCaptionsChannel,
} from '../render/auditLog.js';
import { sidecarJoin, sidecarLeave } from '../sidecar.js';
import {
  getCaptionsStore,
  type CaptionsActive,
} from '../storage/captions.js';

const log = logger.child({ component: 'commands/captions' });

export const captionsCommand = new SlashCommandBuilder()
  .setName('captions')
  .setDescription('Real-time English voice -> translated text captions.')
  .setDMPermission(false)
  .addSubcommand((sub) =>
    sub
      .setName('setup')
      .setDescription('Pick the text channel where captions will be posted.')
      .addChannelOption((opt) =>
        opt
          .setName('channel')
          .setDescription('Text channel to post captions in.')
          .addChannelTypes(ChannelType.GuildText)
          .setRequired(true),
      ),
  )
  .addSubcommand((sub) =>
    sub
      .setName('on')
      .setDescription('Start captioning your current voice channel.')
      .addStringOption((opt) => {
        opt
          .setName('target')
          .setDescription('Target language for captions.')
          .setRequired(true);
        for (const key of TARGET_KEYS) {
          opt.addChoices({
            name: `${TARGETS[key].icon} ${TARGETS[key].displayName}`,
            value: key,
          });
        }
        return opt;
      }),
  )
  .addSubcommand((sub) =>
    sub.setName('off').setDescription('Stop captioning.'),
  )
  .addSubcommand((sub) =>
    sub
      .setName('status')
      .setDescription('Show the current captions configuration and state.'),
  );

export const handleCaptionsCommand = async (
  interaction: ChatInputCommandInteraction,
): Promise<void> => {
  const sub = interaction.options.getSubcommand(true);
  switch (sub) {
    case 'setup':
      return handleSetup(interaction);
    case 'on':
      return handleOn(interaction);
    case 'off':
      return handleOff(interaction);
    case 'status':
      return handleStatus(interaction);
    default:
      await interaction.reply({
        content: `Unknown subcommand: ${sub}`,
        ephemeral: true,
      });
  }
};

const replyError = (
  interaction: ChatInputCommandInteraction,
  message: string,
): Promise<unknown> =>
  interaction.reply({ content: message, ephemeral: true });

// ---- /captions setup -------------------------------------------------------

const handleSetup = async (
  interaction: ChatInputCommandInteraction,
): Promise<void> => {
  if (!interaction.guild || !interaction.member) {
    await replyError(interaction, 'Use this in a server.');
    return;
  }

  const member = interaction.member as GuildMember;
  if (!member.permissions.has(PermissionFlagsBits.ManageChannels)) {
    await replyError(
      interaction,
      'You need the **Manage Channels** permission to run `/captions setup`.',
    );
    return;
  }

  const channel = interaction.options.getChannel('channel', true);
  if (channel.type !== ChannelType.GuildText) {
    await replyError(interaction, 'Channel must be a text channel.');
    return;
  }

  const store = getCaptionsStore();
  await store.setConfig(interaction.guild.id, { textChannelId: channel.id });

  log.info(
    { guildId: interaction.guild.id, textChannelId: channel.id, by: member.id },
    'captions setup',
  );

  await interaction.reply({
    content: `Captions will be posted in <#${channel.id}>. Members can now run \`/captions on\`.`,
    ephemeral: true,
  });

  await postAuditLine(
    interaction.client,
    interaction.guild,
    `⚙ Captions channel set to <#${channel.id}> by <@${member.id}>.`,
  );
};

// ---- /captions on ----------------------------------------------------------

const handleOn = async (
  interaction: ChatInputCommandInteraction,
): Promise<void> => {
  if (!interaction.guild || !interaction.member) {
    await replyError(interaction, 'Use this in a server.');
    return;
  }
  const member = interaction.member as GuildMember;
  const targetRaw = interaction.options.getString('target', true);
  if (!isTargetKey(targetRaw)) {
    await replyError(interaction, `Unknown target language: ${targetRaw}.`);
    return;
  }
  const target: TargetKey = targetRaw;

  const store = getCaptionsStore();
  const config = await store.getConfig(interaction.guild.id);
  if (!config) {
    await replyError(
      interaction,
      'No captions channel configured yet. An admin must run `/captions setup` first.',
    );
    return;
  }

  const memberVc = member.voice.channelId;
  if (!memberVc) {
    await replyError(
      interaction,
      'Join a voice channel first, then run `/captions on`.',
    );
    return;
  }

  const captionsChannel = await interaction.guild.channels.fetch(
    config.textChannelId,
  );
  if (!captionsChannel || captionsChannel.type !== ChannelType.GuildText) {
    await replyError(
      interaction,
      `The configured captions channel <#${config.textChannelId}> is missing or not a text channel. Re-run \`/captions setup\`.`,
    );
    return;
  }
  const me = interaction.guild.members.me;
  if (!me) {
    await replyError(interaction, 'Bot member not loaded; try again.');
    return;
  }
  const perms = captionsChannel.permissionsFor(me);
  if (
    !perms ||
    !perms.has(PermissionFlagsBits.ViewChannel) ||
    !perms.has(PermissionFlagsBits.SendMessages) ||
    !perms.has(PermissionFlagsBits.EmbedLinks)
  ) {
    await replyError(
      interaction,
      `I can't post in <#${config.textChannelId}> — I need View Channel, Send Messages, and Embed Links there.`,
    );
    return;
  }

  const active = await store.getActive(interaction.guild.id);

  // Already active — same VC: hot-switch language; different VC: reject.
  if (active) {
    if (active.voiceChannelId !== memberVc) {
      await replyError(
        interaction,
        `Captions are already active in <#${active.voiceChannelId}>. Run \`/captions off\` there first.`,
      );
      return;
    }
    if (active.target === target) {
      await replyError(
        interaction,
        `Captions are already on with **${TARGETS[target].displayName}** ${TARGETS[target].icon}.`,
      );
      return;
    }
    // Hot-switch language. No sidecar bounce.
    const updated: CaptionsActive = {
      ...active,
      target,
      activatedBy: member.id,
    };
    await store.setActive(interaction.guild.id, updated);
    log.info(
      {
        guildId: interaction.guild.id,
        from: active.target,
        to: target,
        by: member.id,
      },
      'language switched',
    );

    const captionsChannel = await resolveCaptionsChannel(
      interaction.client,
      interaction.guild,
    );
    if (captionsChannel && updated.markerMessageId) {
      await editMarkerToLanguageSwitched(
        interaction.client,
        interaction.guild,
        captionsChannel,
        updated.markerMessageId,
        {
          voiceChannelId: updated.voiceChannelId,
          target,
          activatedById: member.id,
        },
      );
    }
    await postAuditLine(
      interaction.client,
      interaction.guild,
      `🔁 Language switched to ${TARGETS[target].icon} **${TARGETS[target].displayName}** by <@${member.id}>.`,
    );

    await interaction.reply({
      content: `Switched captions to **${TARGETS[target].displayName}** ${TARGETS[target].icon}.`,
      ephemeral: true,
    });
    return;
  }

  // Fresh activation.
  await interaction.deferReply({ ephemeral: true });
  try {
    await sidecarJoin({
      guildId: interaction.guild.id,
      voiceChannelId: memberVc,
      target,
    });
  } catch (err) {
    log.error({ err, guildId: interaction.guild.id }, 'sidecar join failed');
    await interaction.editReply(
      'Failed to start captions (voice service unreachable). Try again in a moment.',
    );
    return;
  }

  const marker = await postActivationMarker(captionsChannel, {
    voiceChannelId: memberVc,
    target,
    activatedById: member.id,
  });

  const fresh: CaptionsActive = {
    voiceChannelId: memberVc,
    target,
    activatedBy: member.id,
    activatedAt: Date.now(),
    markerMessageId: marker?.id ?? null,
  };
  await store.setActive(interaction.guild.id, fresh);
  log.info(
    {
      guildId: interaction.guild.id,
      vc: memberVc,
      target,
      by: member.id,
      markerMessageId: fresh.markerMessageId,
    },
    'captions on',
  );

  await interaction.editReply(
    `Captions on — see <#${captionsChannel.id}> for the live feed.`,
  );
};

// ---- /captions off ---------------------------------------------------------

const handleOff = async (
  interaction: ChatInputCommandInteraction,
): Promise<void> => {
  if (!interaction.guild || !interaction.member) {
    await replyError(interaction, 'Use this in a server.');
    return;
  }
  const member = interaction.member as GuildMember;
  const store = getCaptionsStore();
  const active = await store.getActive(interaction.guild.id);
  if (!active) {
    await replyError(interaction, "Captions aren't on right now.");
    return;
  }
  if (member.voice.channelId !== active.voiceChannelId) {
    await replyError(
      interaction,
      `You must be in <#${active.voiceChannelId}> to stop captions.`,
    );
    return;
  }

  await interaction.deferReply({ ephemeral: true });
  await tearDownSession(interaction.client, interaction.guild, active, {
    actorId: member.id,
    reason: 'manual',
  });
  await interaction.editReply('Captions stopped.');
};

// ---- /captions status ------------------------------------------------------

const handleStatus = async (
  interaction: ChatInputCommandInteraction,
): Promise<void> => {
  if (!interaction.guild) {
    await replyError(interaction, 'Use this in a server.');
    return;
  }
  const store = getCaptionsStore();
  const [config, active] = await Promise.all([
    store.getConfig(interaction.guild.id),
    store.getActive(interaction.guild.id),
  ]);

  const lines: string[] = [];
  if (config) {
    lines.push(`**Captions channel:** <#${config.textChannelId}>`);
  } else {
    lines.push('**Captions channel:** _not configured — run `/captions setup`_');
  }

  if (active) {
    const t = TARGETS[active.target];
    const since = Math.round((Date.now() - active.activatedAt) / 1000);
    lines.push(
      `**Active:** translating <#${active.voiceChannelId}> to ${t.icon} **${t.displayName}**`,
      `**Activated by:** <@${active.activatedBy}>  (${since}s ago)`,
    );
  } else {
    lines.push('**Active:** off');
  }

  await interaction.reply({ content: lines.join('\n'), ephemeral: true });
};

// ---- shared teardown -------------------------------------------------------

export type TearDownReason = 'manual' | 'button' | 'empty-vc';

export const tearDownSession = async (
  client: Client,
  guild: Guild,
  active: CaptionsActive,
  meta: { actorId: string | null; reason: TearDownReason },
): Promise<void> => {
  try {
    await sidecarLeave({
      guildId: guild.id,
      voiceChannelId: active.voiceChannelId,
    });
  } catch (err) {
    log.warn({ err, guildId: guild.id }, 'sidecar leave failed; continuing');
  }
  await getCaptionsStore().clearActive(guild.id);
  log.info(
    {
      guildId: guild.id,
      vc: active.voiceChannelId,
      reason: meta.reason,
      by: meta.actorId,
    },
    'captions off',
  );

  const captionsChannel = await resolveCaptionsChannel(client, guild);
  if (captionsChannel && active.markerMessageId) {
    await editMarkerToStopped(captionsChannel, active.markerMessageId, {
      target: active.target,
      stoppedById: meta.actorId,
      reason: meta.reason,
    });
  }
  const auditLine =
    meta.reason === 'empty-vc'
      ? '🛑 Captions stopped — voice channel is empty.'
      : meta.actorId
        ? `🛑 Captions stopped by <@${meta.actorId}>.`
        : '🛑 Captions stopped.';
  await postAuditLine(client, guild, auditLine);
};
