import { env } from './env.js';
import { logger } from './logger.js';
import { TARGETS, type TargetKey } from './languages.js';

const log = logger.child({ component: 'mt' });

export type TranslateInput = {
  text: string;
  target: TargetKey;
};

export type TranslateOutput = {
  translation: string;
  latencyMs: number;
};

export const translate = async (
  input: TranslateInput,
): Promise<TranslateOutput> => {
  const start = performance.now();

  if (env.BOT_MOCK_PIPELINE) {
    const fake = `[mock-${input.target}] ${input.text}`;
    log.debug(
      { text: input.text, target: input.target, mock: true },
      'mt translate (mock)',
    );
    return {
      translation: fake,
      latencyMs: Math.round(performance.now() - start),
    };
  }

  const url = `${env.MT_URL}/translate`;
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      text: input.text,
      source: 'eng_Latn',
      target: TARGETS[input.target].translatorCode,
    }),
    signal: AbortSignal.timeout(15_000),
  });
  if (!res.ok) {
    const body = await res.text().catch(() => '<unreadable>');
    throw new Error(`mt /translate failed: ${res.status} ${body}`);
  }
  const data = (await res.json()) as { translation?: unknown };
  if (typeof data.translation !== 'string') {
    throw new Error('mt /translate returned non-string translation');
  }
  return {
    translation: data.translation,
    latencyMs: Math.round(performance.now() - start),
  };
};
