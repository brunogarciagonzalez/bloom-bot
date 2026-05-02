export const TARGETS = {
  spanish: {
    displayName: 'Spanish',
    icon: '🇪🇸',
    translatorCode: 'spa_Latn',
    script: 'latin',
    direction: 'ltr',
    accentColor: 0xc60b1e,
  },
  arabic: {
    displayName: 'Arabic',
    icon: '🇵🇸',
    translatorCode: 'arb_Arab',
    script: 'arabic',
    direction: 'rtl',
    accentColor: 0x009639,
  },
  sorani: {
    displayName: 'Sorani Kurdish',
    icon: '🇮🇶',
    translatorCode: 'ckb_Arab',
    script: 'arabic',
    direction: 'rtl',
    accentColor: 0xed1c24,
  },
  kurmanji: {
    displayName: 'Kurmanji Kurdish',
    icon: '🇹🇷',
    translatorCode: 'kmr_Latn',
    script: 'latin',
    direction: 'ltr',
    accentColor: 0xfecb00,
  },
} as const satisfies Record<string, TargetSpec>;

export type TargetKey = keyof typeof TARGETS;
export type TargetSpec = {
  readonly displayName: string;
  readonly icon: string;
  readonly translatorCode: string;
  readonly script: 'latin' | 'arabic';
  readonly direction: 'ltr' | 'rtl';
  readonly accentColor: number;
};

export const TARGET_KEYS = Object.keys(TARGETS) as TargetKey[];

export const isTargetKey = (v: string): v is TargetKey =>
  Object.prototype.hasOwnProperty.call(TARGETS, v);
