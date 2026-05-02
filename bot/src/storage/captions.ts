import { Redis } from 'ioredis';

import { env } from '../env.js';
import { isTargetKey, type TargetKey } from '../languages.js';

const ACTIVE_TTL_SECONDS = 19 * 60 * 60;

export type CaptionsConfig = {
  textChannelId: string;
};

export type CaptionsActive = {
  voiceChannelId: string;
  target: TargetKey;
  activatedBy: string;
  activatedAt: number;
  markerMessageId: string | null;
};

const configKey = (guildId: string) => `captions:config:${guildId}`;
const activeKey = (guildId: string) => `captions:active:${guildId}`;

const parseConfig = (raw: string | null): CaptionsConfig | null => {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as unknown;
    if (
      parsed &&
      typeof parsed === 'object' &&
      'textChannelId' in parsed &&
      typeof (parsed as CaptionsConfig).textChannelId === 'string'
    ) {
      return { textChannelId: (parsed as CaptionsConfig).textChannelId };
    }
  } catch {
    // fall through
  }
  return null;
};

const parseActive = (raw: string | null): CaptionsActive | null => {
  if (!raw) return null;
  try {
    const p = JSON.parse(raw) as Record<string, unknown>;
    if (
      typeof p.voiceChannelId === 'string' &&
      typeof p.target === 'string' &&
      isTargetKey(p.target) &&
      typeof p.activatedBy === 'string' &&
      typeof p.activatedAt === 'number'
    ) {
      const markerMessageId =
        typeof p.markerMessageId === 'string' ? p.markerMessageId : null;
      return {
        voiceChannelId: p.voiceChannelId,
        target: p.target,
        activatedBy: p.activatedBy,
        activatedAt: p.activatedAt,
        markerMessageId,
      };
    }
  } catch {
    // fall through
  }
  return null;
};

export class CaptionsStore {
  constructor(private readonly redis: Redis) {}

  async getConfig(guildId: string): Promise<CaptionsConfig | null> {
    return parseConfig(await this.redis.get(configKey(guildId)));
  }

  async setConfig(guildId: string, config: CaptionsConfig): Promise<void> {
    await this.redis.set(configKey(guildId), JSON.stringify(config));
  }

  async getActive(guildId: string): Promise<CaptionsActive | null> {
    return parseActive(await this.redis.get(activeKey(guildId)));
  }

  async setActive(guildId: string, active: CaptionsActive): Promise<void> {
    await this.redis.set(
      activeKey(guildId),
      JSON.stringify(active),
      'EX',
      ACTIVE_TTL_SECONDS,
    );
  }

  async clearActive(guildId: string): Promise<void> {
    await this.redis.del(activeKey(guildId));
  }
}

let singleton: CaptionsStore | null = null;
let redisSingleton: Redis | null = null;

export const getCaptionsStore = (): CaptionsStore => {
  if (!singleton) {
    redisSingleton = new Redis(env.REDIS_URL);
    singleton = new CaptionsStore(redisSingleton);
  }
  return singleton;
};

export const closeCaptionsStore = async (): Promise<void> => {
  if (redisSingleton) {
    await redisSingleton.quit();
    redisSingleton = null;
    singleton = null;
  }
};
