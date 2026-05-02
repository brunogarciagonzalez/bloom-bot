import { env } from './env.js';
import { logger } from './logger.js';
import type { TargetKey } from './languages.js';

export type VoiceJoinReq = {
  guildId: string;
  voiceChannelId: string;
  target: TargetKey;
};

export type VoiceLeaveReq = {
  guildId: string;
  voiceChannelId: string;
};

const log = logger.child({ component: 'sidecar' });

const post = async (path: string, body: unknown): Promise<void> => {
  if (env.BOT_MOCK_PIPELINE) {
    log.info({ path, body, mock: true }, 'sidecar call (mock)');
    return;
  }

  const url = `${env.SIDECAR_BASE_URL}${path}`;
  const res = await fetch(url, {
    method: 'POST',
    headers: {
      'content-type': 'application/json',
      'x-bot-secret': env.SIDECAR_SHARED_SECRET,
    },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(5000),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => '<unreadable body>');
    throw new Error(`sidecar ${path} failed: ${res.status} ${text}`);
  }
};

export const sidecarJoin = (req: VoiceJoinReq): Promise<void> =>
  post('/voice/join', req);

export const sidecarLeave = (req: VoiceLeaveReq): Promise<void> =>
  post('/voice/leave', req);
