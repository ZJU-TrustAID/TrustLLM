export type TokenLabel = 'green' | 'red' | 'neutral' | 'positive' | 'negative' | 'masked';

export interface TokenAnnotation {
  text: string;
  label: TokenLabel;
  token_id?: number;
  position?: number;
  evidence?: number;
  layers?: number[];
  mean_g?: number;
  masked?: boolean;
  mask_reason?: 'context' | 'repeated' | null;
}

export interface DetectionMetrics {
  z_score: number | null;
  score_kind?: 'z' | 'sum';
  score_value?: number;
  p_value?: number | null;
  p_threshold?: number | null;
  green_fraction: number | null;
  positive_fraction?: number | null;
  mean_g?: number | null;
  num_scored_tokens: number;
  is_watermarked: boolean;
  threshold?: number;
  reason?: string | null;
}

export interface DemoVariant {
  label: string;
  description: string;
  text: string;
  tokens: TokenAnnotation[];
  detection: DetectionMetrics;
  attack_method?: string;
  token_spacing?: 'verbatim';
}

export interface DemoScenario {
  mode?: 'live' | 'preset';
  id: string;
  title: string;
  description: string;
  prompt: string;
  model: string;
  watermark: {
    type: string;
    gamma?: number;
    delta?: number;
    z_threshold?: number;
    prefix_length?: number;
    ngram_len?: number;
    depth?: number;
    scheme?: string;
    context_length?: number;
  };
  attack?: {
    type: string;
    temperature?: number;
    top_p?: number;
    max_new_tokens?: number;
  };
  variants: DemoVariant[];
}
