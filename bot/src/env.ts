import { z } from 'zod';

const schema = z.object({
  BOT_TOKEN: z.string().min(1),
  CLIENT_ID: z.string().min(1),
  GUILD_ID: z.string().optional(),

  REDIS_URL: z.string().url().default('redis://127.0.0.1:6379'),

  STT_URL: z.string().url().default('http://127.0.0.1:8000'),
  MT_URL: z.string().url().default('http://127.0.0.1:8080'),

  SIDECAR_BASE_URL: z.string().url().default('http://127.0.0.1:9090'),
  SIDECAR_SHARED_SECRET: z.string().min(16),

  BOT_INGEST_PORT: z.coerce.number().int().positive().default(8000),

  POSTHOG_API_KEY: z.string().optional(),
  POSTHOG_HOST: z.string().url().default('https://app.posthog.com'),
  HEARTBEAT_URL: z.string().url().optional(),

  BOT_MOCK_PIPELINE: z
    .string()
    .optional()
    .transform((v) => v === '1' || v === 'true'),

  LOG_LEVEL: z.enum(['trace', 'debug', 'info', 'warn', 'error', 'fatal']).default('info'),
  NODE_ENV: z.enum(['development', 'production', 'test']).default('development'),
});

const parsed = schema.safeParse(process.env);
if (!parsed.success) {
  console.error('Invalid environment:', parsed.error.format());
  process.exit(1);
}

export const env = parsed.data;
export type Env = typeof env;
