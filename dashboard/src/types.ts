// Types derived from real responses of the Phantom brain API (phantom/server/app.py).

export type Dict<T = unknown> = Record<string, T>;

export interface PluginStatus {
  connected: boolean;
  since: number | null;
  hello: { plugin?: string; map?: string; tickrate?: number; driver?: string; backend?: string; probe?: string } & Dict;
  snapshots: number;
  snapshot_age_s: number | null;
  rtt_ms: number | null;
  probe: Dict;
  errors: string[];
  scenario_results: Dict[];
}

export interface ServerStatus {
  steamcmd: boolean;
  cs2_exe: boolean;
  metamod: boolean;
  css: boolean;
  plugin: boolean;
  gameinfo: boolean;
  metamod_in_gameinfo: boolean;
  running: boolean;
  pid: number | null;
  paths: Dict<string>;
  installed: boolean;
}

export interface Level {
  id: string;
  name_ru: string;
  name_en: string;
  reaction_mult?: number;
  aim_noise_mult?: number;
  fitts_mult?: number;
  detect_mult?: number;
  temperature?: number;
  coordination?: number;
  mistake_rate?: number;
  counter_strafe_mult?: number;
  rating?: number;
}

export interface AdaptiveState {
  user_rating: number;
  bot_rating: number;
  n: number;
  target_win: number;
}

export interface Attempt {
  scenario: string;
  zone: string;
  phase: string;
  result: string | null;
  kills: number;
  deaths: number;
  ttfs: number[];
  notes: Dict;
  roles: Dict;
}

export interface RuntimePerf {
  updates: number;
  mean_ms: number;
  p50_ms: number;
  p95_ms: number;
  p99_ms: number;
  max_ms: number;
}

export interface RuntimeBot {
  state: string;
  profile: string;
  level: string;
  attention: number;
  confidence: number;
  reasons: unknown;
}

export interface RuntimeView {
  plans: unknown;
  bots: Dict<RuntimeBot>;
  perf: RuntimePerf;
}

export interface SessionHistoryItem {
  scenario: string;
  result: string;
  ttfs: number[];
  t: number;
}

export interface SessionState {
  status: string;
  error: string;
  mode: string | null;
  map: string;
  difficulty: string;
  level: Level | null;
  settings: Dict;
  attempt: Attempt | null;
  adaptive: AdaptiveState;
  history: SessionHistoryItem[];
  runtime: RuntimeView | null;
}

export interface ModelPerf {
  n: number;
  p50_ms?: number;
  p95_ms?: number;
  providers?: string[];
  kind?: string;
  version?: string;
}

export interface TrainingStatus {
  stage: string;
  running: boolean;
  exit_code?: number;
  started?: number;
  updated?: number;
  message?: string;
  log?: string[];
  epoch?: number;
  epochs?: number;
  train_loss?: number;
  val_loss?: number;
  demos_total?: number;
  demos_valid?: number;
  current?: string;
  done?: number;
  report?: string;
  [k: string]: unknown;
}

export interface SystemInfo {
  platform: string;
  python: string;
  cpu_percent?: number;
  ram_used_gb?: number;
  ram_total_gb?: number;
  brain_rss_mb?: number;
  psutil?: string;
  gpu: null | { name: string; util_percent: number; mem_used_mb: number; mem_total_mb: number } | { error: string };
}

export interface WorldBrief {
  map?: string;
  tick?: number;
  phase?: string;
  round?: number;
  time_left?: number;
  score?: [number, number];
  players?: { slot: number; name: string; bot: boolean; team: string; alive: boolean; hp: number; place: string }[];
}

export interface Status {
  time: number;
  plugin: PluginStatus;
  server: ServerStatus;
  session: SessionState;
  world: WorldBrief;
  model: ModelPerf | null;
  training: TrainingStatus;
  system: SystemInfo;
}

export interface ModeInfo {
  id: string;
  name_ru: string;
  name_en: string;
  round_based: boolean;
  description_ru: string;
  description_en: string;
  params: Dict<string>;
}

export interface MapInfo {
  map: string;
  display_name: string;
  priority: number;
  status: string;
  nav_source: string;
  notes: string;
  has_in_game_export: boolean;
  has_nav: boolean;
  has_stats: boolean;
  areas: number;
  places: string[];
  spawns: { T?: number; CT?: number };
  model: string;
}

export type Provenance = "experimental" | "demo_derived" | "template" | "blend";

export interface FittedValue {
  value: number;
  measurement: string;
  raw: number;
  rule: string;
  samples: number;
}

export interface ProfileEvidence {
  note?: string;
  demos?: string[];
  maps?: string[];
  fitted?: Dict<FittedValue>;
  matched_players?: { steamid: string; name: string; map: string }[];
  identity_note?: string;
  not_fitted?: string[];
  time_to_first_shot_fit?: { mu_s: number; sigma_s: number; tau_s: number; n: number } | null;
  components?: { id: string; provenance: string; weight: number }[];
  [k: string]: unknown;
}

export type ParamGroup = Dict<number | boolean | string | Dict<number>>;

export interface Profile {
  id: string;
  name: string;
  provenance: Provenance;
  description: string;
  reference_player: string;
  aim: ParamGroup;
  reaction: ParamGroup;
  cognition: ParamGroup;
  style: ParamGroup;
  evidence: ProfileEvidence;
}

export interface DifficultyResp {
  levels: Level[];
  adaptive: AdaptiveState;
  current_adaptive_level: Level;
  calibration: unknown;
}

export interface DemoFile {
  file: string;
  size_mb: number;
  demo_id: string;
  parsed: boolean;
  map: string | null;
  rows: number | null;
}

export interface DemoInfo {
  path: string;
  demo_id: string;
  size: number;
  map_name: string;
  patch_version: string;
  server_name: string;
  valid: boolean;
  error: string;
}

export interface DemoRounds {
  demo_id: string;
  file: string;
  map: string;
  rounds: number[];
  players: { steamid: string; name: string }[];
}

export interface Metrics {
  nll: number;
  top1: number;
  top3: number;
  n: number;
}

export interface ModelVersion {
  version: string;
  map: string;
  created?: number;
  seq_len?: number;
  split?: { train_demos?: string[]; val_demos?: string[]; train_n?: number; val_n?: number };
  results: Dict<Metrics>;
  best_kind?: string;
  best_val?: Metrics;
  path?: string;
  pretrained?: boolean;
}

export interface ModelsResp {
  registry: { versions: ModelVersion[]; active: Dict<string> };
  pretrained: ModelVersion[];
}

export interface GroupRow {
  key: string;
  n: number;
  w: number;
  d: number | null;
}

export interface Summary {
  attempts: number;
  wins: number;
  win_rate: number | null;
  avg_duration_s: number | null;
  ttfs_n: number;
  ttfs_median_s: number | null;
}

export interface HardRow {
  mode: string;
  scenario: string;
  zone: string;
  n: number;
  wr: number;
}

export interface StatsSummary {
  period: string;
  summary: Summary;
  by_mode: GroupRow[];
  by_zone: GroupRow[];
  by_profile: GroupRow[];
  by_difficulty: GroupRow[];
  hardest: HardRow[];
}

export interface ProgressRow {
  bucket: string;
  n: number;
  w: number;
}

export interface AttemptRow {
  id: number;
  session_id: number;
  started: number;
  ended: number;
  mode: string;
  map: string;
  scenario: string;
  zone: string;
  difficulty: string;
  difficulty_rating: number | null;
  profile: string;
  result: string;
  kills: number;
  deaths: number;
  damage: number;
  duration: number;
  details: string;
}

export interface SessionRow {
  id: number;
  started: number;
  ended: number | null;
  mode: string;
  map: string;
  difficulty: string;
  settings: string;
  attempts: number;
  wins: number | null;
}

export interface HistoryResp {
  attempts: AttemptRow[];
  sessions: SessionRow[];
}

export interface Recommendation {
  mode: string;
  zone: string;
  reason_ru: string;
  reason_en: string;
}

export interface RatingRow {
  id: number;
  t: number;
  mode: string;
  user_rating: number;
  bot_rating: number;
}

export interface TtfsPoint {
  t: number;
  value: number;
}

export interface ScenarioItem {
  file: string;
  name: string;
  map: string;
  players: number;
}

export interface Check {
  name: string;
  ok: boolean;
  detail: string;
}

export interface DiagnosticsResp {
  checks: Check[];
  bridge_errors: string[];
}
