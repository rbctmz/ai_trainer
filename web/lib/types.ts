// Automatic snapshots (#623 M3); all paths and eligibility stay server-owned.
export interface BackupStatus {
  state: "disabled" | "unknown" | "ready" | "degraded";
  last_checked_at: string | null;
  last_snapshot_at: string | null;
  last_snapshot_id: string | null;
  reason_code: "backup_busy" | "backup_timeout" | "backup_io_error" | "backup_integrity_failed" | "backup_identity_unknown" | "backup_state_unwritable" | "backup_retention_failed" | "backup_reset_pins_unknown" | null;
}

export interface CloudStorageUsage {
  bytes_used: number;
  measured_at: string;
  warning: boolean;
}

export interface CloudBackupStatus {
  state: "disabled" | "unknown" | "ready" | "stale" | "degraded";
  last_attempt_at: string | null;
  last_verified_at: string | null;
  last_covered_check_at: string | null;
  last_drill_at: string | null;
  reason_code: "cloud_busy" | "cloud_config_invalid" | "cloud_identity_unknown" | "cloud_snapshot_invalid" | "cloud_credentials_unavailable" | "cloud_auth_failed" | "cloud_network_failed" | "cloud_timeout" | "cloud_state_unwritable" | "cloud_local_backup_unavailable" | null;
  drill_warning: "cloud_drill_due" | "cloud_drill_failed" | null;
  storage_usage: CloudStorageUsage | null;
}

export interface OperationalState {
  status: "error" | "empty" | "stale" | "ready";
  mode: "demo" | "live";
  demo: boolean;
  empty: boolean;
  stale: boolean;
  latest_data_at: string | null;
  sync_state: string;
  error: Record<string, unknown> | null;
  backup: BackupStatus;
}

// Рукописное зеркало JSON-ответов FastAPI, которые читает web/.
// Реестр эндпоинтов и сценариев: tests/contracts/registry.json.
// При изменении ответа или типов: обнови этот файл, затем
//   npm --prefix web run contract:extract
// и прогони python -m pytest tests/smoke/test_web_contract_drift.py -q —
// CI (job web-contract) проверяет свежесть артефакта на каждом PR.

export type Tone = "danger" | "warning" | "success" | "neutral";

export type ReadinessSnapshotStatus = "unknown" | "low" | "limited" | "ready" | "strong" | "stale";

// Issue #557: observation provenance carried by every readiness factor.
export type ReadinessObservationStatus =
  | "confirmed_today"
  | "outdated"
  | "unverified"
  | "invalid"
  | "missing";

export type ReadinessEvidenceKind = "measurement" | "derived_state";

export type ReadinessFreshnessState = "fresh" | "provisional" | "data_gap";

export interface ReadinessFreshness {
  state: ReadinessFreshnessState | string;
  anchor: string;
  confirmed_today: string[];
  outdated: string[];
  unverified: string[];
  invalid: string[];
  missing: string[];
  intervention_eligible: string[];
  blocked_reason: string | null;
}

export interface ReadinessIneligibleInput {
  key: string;
  observation_status: ReadinessObservationStatus | string | null;
  reason: string;
}

export interface ReadinessSnapshotFactor {
  key: string;
  label: string;
  score: number | null;
  /** Score the intervention channel uses (deduplicated baseline). */
  intervention_score_input?: number | null;
  raw_value: number | null;
  source: string;
  as_of?: string | null;
  observation_as_of?: string | null;
  age_days?: number | null;
  observation_status?: ReadinessObservationStatus | string | null;
  intervention_eligible?: boolean;
  evidence_kind?: ReadinessEvidenceKind | string | null;
  /** Human-readable evidence string produced by the server. */
  evidence?: string | null;
  /** Issue #564: evidence of the intervention channel (deduplicated series). */
  intervention_evidence?: string | null;
}

export interface SubjectiveWellness {
  status: "current" | "stale" | "missing" | "unavailable";
  source: string;
  date: string | null;
  age_days: number | null;
  provider_updated_at: string | null;
  received_at: string | null;
  mapping_version: string;
  answered_current_keys: string[];
  items: {
    key: string;
    label: string;
    value: number | null;
    state: "present" | "missing" | "invalid";
    value_label: string;
  }[];
}

export interface ReadinessLoad {
  ctl: number | null;
  atl: number | null;
  tsb: number | null;
  window_days: number;
  as_of?: string;
  source?: "persisted" | "live";
  snapshot_id?: number;
  revision?: number;
  capture_mode?: "prospective";
  observed_at_utc?: string;
  data_through?: string | null;
}

export interface ReadinessSnapshot {
  tsb?: ReadinessLoad | null;
  subjective_wellness?: SubjectiveWellness;
  score: number | null;
  status: ReadinessSnapshotStatus | string;
  computed_at: string | null;
  is_provisional: boolean;
  source_completeness: number;
  factors: ReadinessSnapshotFactor[];
  missing_inputs: string[];
  stale: boolean;
  reason: string;
  // Issue #557 additive channel: freshness verdict and intervention inputs.
  freshness?: ReadinessFreshness | null;
  intervention_score?: number | null;
  intervention_confidence?: number;
  eligible_inputs?: string[];
  ineligible_inputs?: ReadinessIneligibleInput[];
  intervention_blocked_reason?: string | null;
}

export interface TodayState {
  date: string;
  state_label: string;
  tone: Tone;
  readiness: number;
  tsb: number;
  ctl: number;
  hrv: number | null;
}

export interface WorkoutCard {
  title: string;
  subtitle?: string;
  tss: number;
  sport: string;
  action: string;
  button: string;
}

export interface WeekLoad {
  planned_tss: number;
  actual_tss: number;
  remaining_tss: number;
  forecast_tss: number;
  status: string;
}

export type DayStatus = "today" | "planned" | "done" | "rest" | "empty";

export interface NextDay {
  date: string;
  label: string;
  status: DayStatus;
  status_label: string;
  sport: string;
  tss: number;
}

export interface PlanCard {
  title: string;
  subtitle?: string;
  status: string;
  button: string;
}

export interface NextAction {
  icon: string;
  title: string;
  button: string;
  desc: string;
  reason: string;
  action: string;
}

export interface DashboardSummary {
  today: TodayState;
  workout: WorkoutCard;
  week: WeekLoad;
  next_days: NextDay[];
  plan: PlanCard;
  next_action: NextAction;
}

export interface DashboardResponse {
  has_data: boolean;
  summary: DashboardSummary | null;
  /** Canonical day action, even when activity history is empty. */
  decision_story?: TodayDecisionStory;
  readiness_snapshot?: ReadinessSnapshot;
}

// --- HRV ---
export interface HrvSignal {
  severity: "warning" | "success" | "neutral";
  label: string;
}

export interface HrvSummary {
  has_data: boolean;
  latest: {
    date: string;
    rmssd: number;
    recovery_score: number | null;
    recovery_info: string;
    source: string;
  } | null;
  baseline: { rmssd: number; window_days: number; source: string } | null;
  trend: { date: string; rmssd: number; source: string }[];
  signals: HrvSignal[];
}

// --- Activities ---
export interface Activity {
  activity_id: string;
  activity_name?: string | null;
  session_id?: string | null;
  session_projection?: SessionProjection | null;
  date: string;
  date_label?: string;
  sport: string;
  sport_label?: string;
  duration_minutes: number | null;
  moving_duration_minutes?: number | null;
  distance_km: number | null;
  tss: number | null;
  garmin_training_load?: number | null;
  source_tss?: number | null;
  tss_method?: string | null;
  tss_source?: "power" | "pace" | "heart_rate" | "heuristic" | "stages" | "none" | "unknown";
  tss_ftp_used?: number | null;
  tss_pace_used?: number | null;
  avg_hr: number | null;
  max_hr: number | null;
  elevation_gain: number | null;
  calories: number | null;
  feedback?: ActivityFeedback | null;
  tags?: string[];
  coach_notes?: string | null;
  intervals?: ActivityIntervals | null;
  power_curve?: ActivityPowerCurve | null;
  planned_intervals?: PlanVsFactStep[] | null;
  plan_vs_fact?: PlanVsFact | null;
  swim_series_fact?: SwimSeriesFact | null;
  swim_series_pending?: boolean;
  group_kind?: "multisport";
  group_label?: string;
  segments?: Activity[];
}

export interface ActivityDetailResponse {
  activity: Activity;
}

export interface ActivityFeedback {
  session_rpe_1_10: number | null;
  quality_rating_1_5: number | null;
  grade: string | null;
  foster_load?: number | null;
  note: string | null;
  submitted_at: string | null;
}

export interface ActivityInterval {
  start_index?: number | null;
  moving_time?: number | null;
  elapsed_time?: number | null;
  distance_km?: number | null;
  distance_meters?: number | null;
  average_watts?: number | null;
  average_heartrate?: number | null;
  min_heartrate?: number | null;
  max_heartrate?: number | null;
  average_cadence?: number | null;
  zone?: number | null;
  training_load?: number | null;
  average_speed?: number | null;
  intensity_type?: string | null;
  recorded_moving_time?: number | null;
  recorded_elapsed_time?: number | null;
  source_interval_count?: number;
  source_interval_durations?: number[];
}

export interface ActivityIntervals {
  source?: "garmin" | "intervals" | null;
  analyzed?: string | null;
  intervals: ActivityInterval[];
  groups: ActivityInterval[];
  garmin_laps?: ActivityInterval[];
  paired_event_id?: number | string | null;
  compliance?: number | null;
}

export interface SwimSeriesFactEffort {
  kind: "subjective";
  start_percent: number;
  end_percent: number;
  scope?: "within_node" | "across_repetitions";
}

export interface SwimSeriesFactRound {
  group_id: string;
  number: number;
  total: number;
  name: string;
  instructions: string;
  effort: SwimSeriesFactEffort | null;
}

export interface SwimSeriesRecordedSeries {
  completed_rounds: number;
  rounds: {
    status: "completed" | "skipped" | "unknown";
    steps: { distance_meters: number; active_seconds: number | null; pace_seconds_per_100m: number | null }[];
  }[];
}

export interface SwimSeriesFactStep {
  node_id: string;
  name: string | null;
  instructions: string;
  equipment: string[];
  planned_distance_meters: number;
  observed_distance_meters?: number | null;
  recorded_series?: SwimSeriesRecordedSeries;
  planned_rest_mode: "fixed" | "approximate" | "open" | null;
  planned_rest_seconds: number[] | null;
  planned_rest_breaths: number[] | null;
  effort: SwimSeriesFactEffort | null;
  rounds: SwimSeriesFactRound[];
  observation_indices: number[];
  active_seconds: number | null;
  rest_seconds: number | null;
  elapsed_seconds: number | null;
  pace_seconds_per_100m: number | null;
}

export interface SwimSeriesFact {
  assignment_id: string;
  program_revision: number;
  workout_id: string;
  title: string;
  target_date: string;
  planned_pool_length_meters: number;
  source: "garmin" | "intervals" | null;
  used_fallback: boolean;
  planned_swims: number;
  matched_swims: number;
  unassigned_observations: number;
  steps: SwimSeriesFactStep[];
  rounds: { rounds: SwimSeriesFactRound[]; pace_spread_seconds_per_100m: number | null }[];
}

export interface SwimSeriesFactResponse {
  swim_series_fact: SwimSeriesFact | null;
}

export interface ActivityPowerPeak {
  label: string;
  duration: number;
  watts: number | null;
  watts_per_kg: number | null;
}

export interface ActivityPowerCurve {
  weight?: number | null;
  peaks: ActivityPowerPeak[];
  vo2max_5m?: number | null;
  compound_score_5m?: number | null;
}

export interface PlanVsFactStep {
  type?: string | null;
  duration_seconds?: number | null;
  target_zone?:
    | number
    | {
        type?: string | null;
        low?: number | null;
        high?: number | null;
        relative_low?: number | null;
        relative_high?: number | null;
      }
    | null;
  segment_kind?: string | null;
  repeat_index?: number | null;
  name?: string | null;
}

export interface PlanVsFactMatch {
  planned: PlanVsFactStep;
  actual: ActivityInterval | null;
  duration_delta: number | null;
  zone: { planned: number | null; actual: number | null };
  intensity?: {
    metric: string | null;
    unit: string | null;
    actual_value: number | null;
    actual_relative: number | null;
    target_low: number | null;
    target_high: number | null;
    status: "within" | "below" | "above" | "unavailable";
    average_heartrate: number | null;
  };
  matched: boolean;
}

export interface PlanVsFact {
  alignment_mode: "timeline" | "work_intervals";
  step_matches: PlanVsFactMatch[];
  matches: PlanVsFactMatch[];
  summary: {
    planned_steps: number;
    planned_work_steps: number;
    actual_intervals: number;
    matched_steps: number;
    matched: number;
    intensity_assessed?: number;
    intensity_within?: number;
    planned_duration_minutes?: number | null;
    actual_duration_minutes?: number | null;
    planned_tss?: number | null;
    actual_tss?: number | null;
  };
  plan_replanned_after_delivery?: {
    reason: string;
    delivered_at?: string | null;
    delivery_checkpoint_id?: number | null;
    replanned_checkpoint_id?: number | null;
  } | null;
}

export interface ActivitiesResponse {
  has_data: boolean;
  count: number;
  totals: {
    count?: number;
    distance_km?: number | null;
    duration_hours?: number | null;
    tss?: number | null;
  };
  items: Activity[];
}

// --- Coach ---
export interface ChatSummary {
  id: string;
  title: string;
  date: string | null;
  message_count: number;
  archived?: boolean;
  preview?: string;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  timestamp?: string | null;
}

export type CoachProposalAction =
  | "build_plan"
  | "adjust_plan"
  | "recovery_replan"
  | "create_plan_constraint"
  | "retract_plan_constraint"
  | "repair_plan_day";

export interface CoachProposalEvent {
  type: "proposal";
  proposal_id: number;
  action: CoachProposalAction;
  status: "pending" | "approved" | "rejected" | "failed" | "rolled_back" | string;
  params: Record<string, unknown>;
  preview: Record<string, unknown>;
}

export interface CoachNarrativeEvidenceGate {
  rule_version: string;
  outcome: "pass" | "replaced" | "data_gap" | string;
  reason_codes: string[];
  evidence_version: string;
  evidence_fingerprint: string;
}

// Event protocol (after the agentic finalize refactor): meta → tool_call(s) →
// streamed token(s) of the final synthesized answer → done. No `replace`.
export type CoachEvent =
  | {
      type: "meta";
      cycle_context?: CycleContext;
      chat_id: string;
      load_metrics?: {
        ctl?: number | null;
        atl?: number | null;
        tsb?: number | null;
        metrics_window_days?: number | null;
        as_of_date?: string | null;
        source?: "persisted" | "live";
        snapshot_id?: number;
        revision?: number;
        capture_mode?: "prospective";
        observed_at_utc?: string;
      };
      readiness_snapshot?: ReadinessSnapshot;
      readiness_conflicts?: Record<string, unknown>;
      recovery_replan?: Record<string, unknown>;
    }
  | { type: "tool_call"; name: string; tool_name?: string; status: string }
  | CoachProposalEvent
  | { type: "token"; content: string }
  | {
      type: "done";
      backup?: BackupStatus;
      message_id: string;
      chat_id: string;
      first_token_ms?: number | null;
      evidence_gate?: CoachNarrativeEvidenceGate;
    }
  | { type: "error"; message: string; readiness_snapshot?: ReadinessSnapshot };

// --- Decisions ---
export type CoachDecisionType = "Push" | "Moderate" | "Recovery" | "Monitor";

// Agent Log v2 metadata (issue #501): stable explainability values mirrored
// from models/coach_decisions.py. `unknown` = not captured (legacy rows).
export type DecisionTrigger =
  | "coach_request"
  | "scheduled_check"
  | "provider_sync"
  | "settings_change"
  | "proposal_approved"
  | "manual"
  | "unknown";

export type DecisionScope = "today" | "week" | "plan" | "unknown";

export type DecisionOutcome =
  | "applied"
  | "proposed"
  | "no_change"
  | "rejected"
  | "failed"
  | "rolled_back"
  | "unknown";

export interface CoachDecision {
  id: number;
  date: string;
  time: string;
  decision_type: CoachDecisionType;
  reason: string;
  count?: number;
  first_time?: string;
  workout_id?: string | null;
  chat_id?: string | null;
  message_id?: string | null;
  decision_event_id?: string | null;
  narrative_gate_outcome?: string | null;
  narrative_gate_reason_codes?: string[];
  narrative_gate_rule_version?: string | null;
  narrative_evidence_version?: string | null;
  narrative_evidence_fingerprint?: string | null;
  trigger?: DecisionTrigger | null;
  /** Free-text source evidence for the trigger (e.g. setting or provider
   *  name); chat turns carry their evidence in chat_id/message_id. */
  trigger_source?: string | null;
  scope?: DecisionScope | null;
  outcome?: DecisionOutcome | null;
  revisit_at?: string | null;
  /** Revisit condition text, or the sentinel "no_revisit_required" for an
   *  explicit "no revisit" on new rows; NULL = not captured (legacy row).
   *  Sentinel mirrors models/coach_decisions.py::NO_REVISIT_REQUIRED. */
  revisit_reason?: string | null;
  created_at?: string | null;
}

export interface CoachProposal {
  id: number;
  date: string;
  time?: string;
  action: CoachProposalAction;
  status: "pending" | "approved" | "rejected" | "failed" | "rolled_back" | string;
  params: Record<string, unknown>;
  preview: Record<string, unknown>;
  result?: Record<string, unknown>;
  error?: string | null;
  chat_id?: string | null;
  message_id?: string | null;
  resolved_at?: string | null;
  created_at?: string | null;
  source?: string | null;
  source_key?: string | null;
  decision_event_id?: string | null;
  base_checkpoint_id?: number | null;
  applied_checkpoint_id?: number | null;
  rollback_checkpoint_id?: number | null;
}

export interface CoachDriftMismatch {
  decision_id: number;
  decision_type: CoachDecisionType;
  proposal_id: number;
  action: CoachProposalAction;
  base_checkpoint_id: number;
  applied_checkpoint_id: number;
  total_tss_before: number;
  total_tss_after: number;
  total_tss_delta: number;
  actual_direction: "increase" | "decrease";
}

export interface CoachDriftDataGap {
  decision_id?: number | null;
  decision_type?: CoachDecisionType | null;
  proposal_id?: number | null;
  action?: CoachProposalAction | null;
  reason: string;
  evidence?: Record<string, unknown>;
}

export interface CoachDriftReport {
  state: "ready" | "data_gap";
  decision_count: number;
  linked_proposal_count: number;
  compared_count: number;
  no_change_count: number;
  mismatch_count: number;
  mismatches: CoachDriftMismatch[];
  data_gap_count: number;
  data_gaps: CoachDriftDataGap[];
}

export interface RecoveryConflictRule {
  severity: string;
  kind: string;
}

export interface RecoveryDecision {
  id: number;
  fingerprint: string;
  date: string;
  time?: string;
  outcome: "silence" | "data_gap" | "conflict" | string;
  reason: string;
  report: Record<string, unknown>;
  /** Deduped display projection of `report.conflicts` (one row per unique
   *  severity·rule), built by the API so the card never repeats a rule. */
  conflict_rules?: RecoveryConflictRule[];
  plan_checkpoint_id?: number | null;
  proposal_id?: number | null;
  created_at?: string | null;
}

export interface RecoveryDecisionDay {
  date: string;
  recovery_decisions: RecoveryDecision[];
}

export interface CoachDecisionDay {
  date: string;
  decisions: CoachDecision[];
}

export interface CoachProposalDay {
  date: string;
  proposals: CoachProposal[];
}

export interface CoachDecisionsResponse {
  has_data: boolean;
  count: number;
  days: CoachDecisionDay[];
  proposal_count?: number;
  proposal_days?: CoachProposalDay[];
  pending_proposal_count?: number;
  pending_proposal_days?: CoachProposalDay[];
  recovery_count?: number;
  recovery_days?: RecoveryDecisionDay[];
  drift_report?: CoachDriftReport;
  operational_state?: OperationalState;
}

// --- Sleep ---
export interface SleepSummary {
  has_data: boolean;
  latest: {
    date: string;
    hours: number | null;
    score: number | null;
    score_source: string;
    duration_source: string;
    efficiency: number | null;
    efficiency_source: string;
    awakenings: number | null;
    awake_minutes: number | null;
    stages: { deep: number | null; light: number | null; rem: number | null };
    stages_available: boolean;
  } | null;
  averages: {
    hours: number | null;
    score: number | null;
    score_source: string;
    duration_source: string;
    window_days: number;
  } | null;
  trend: {
    date: string;
    hours: number;
    score: number | null;
    score_source: string;
    duration_source: string;
  }[];
}

// --- Athlete profile ---
export interface SportLthr {
  status: "valid" | "missing" | "invalid" | "ambiguous";
  bpm: number | null;
  source: string | null;
  observed_at: string | null;
}

export interface LthrBySport {
  bike: SportLthr;
  run: SportLthr;
  swim: SportLthr;
}

export interface AthleteProfile {
  ftp: number | null;
  weight_kg: number | null;
  /** Legacy input for actual load, not a sport-specific target. */
  lthr: number | null;
  lthr_by_sport: LthrBySport | null;
  threshold_pace_seconds_per_km: number | null;
  threshold_pace_source: string | null;
  threshold_pace_synced_at: string | null;
  swim_threshold_pace_seconds_per_100m: number | null;
  swim_threshold_pace_source: string | null;
  swim_threshold_pace_synced_at: string | null;
  source: string | null;
  synced_at: string | null;
}

export interface ThresholdDriftWarning {
  kind: string;
  source_value: number;
  used_value: number;
  pct: number;
  message: string;
}

export type ThresholdSource = "manual" | "profile" | "legacy_profile" | "env" | "builtin_default" | null;

export interface ThresholdValue {
  value: number | null;
  source: ThresholdSource;
}

export interface ThresholdContexts {
  tss: ThresholdValue;
  planning: ThresholdValue;
}

export interface EffectiveFtpThreshold extends ThresholdContexts {
  manual_value: number | null;
  manual_at: string | null;
  profile_value: number | null;
  profile_synced_at: string | null;
  after_reset: ThresholdContexts;
}

export interface SetFtpThresholdRequest {
  value: number;
}

export type LthrSport = "bike" | "run" | "swim";

export interface EffectiveLthrThreshold extends ThresholdContexts {
  manual_value: number | null;
  manual_at: string | null;
  profile_value: number | null;
  profile_synced_at: string | null;
  profile_status: "valid" | "missing" | "invalid" | "ambiguous" | "legacy";
  planning_usage: "run_fallback" | "not_used";
  after_reset: ThresholdContexts;
}

export interface EffectiveLthrBySport {
  bike: EffectiveLthrThreshold;
  run: EffectiveLthrThreshold;
  swim: EffectiveLthrThreshold;
}

export interface SetLthrThresholdRequest {
  value: number;
}

/** #953. Estimates describe past efforts. Only the server can authorize adoption. */
export type LthrEstimateReason =
  | "no_history" | "no_heart_rate" | "no_continuous_effort" | "no_intensity"
  | "one_day" | "too_old" | "disagreement" | "already_manual";

export interface LthrObservation {
  date: string;
  source: "activity" | "garmin_lap" | "intervals_lap" | "garmin_test";
  minutes: number;
  avg_hr: number;
  basis: "power" | "pace" | "css" | "rpe";
  /** Percent of reference power or speed, or the athlete's effort score out of 10. */
  intensity: number;
}

export interface LthrHistoryEstimate {
  status: "available" | "insufficient" | "stale" | "inconsistent";
  reason: LthrEstimateReason | null;
  quality: "limited" | "consistent" | null;
  value: number | null;
  activity_count: number;
  evidence: LthrObservation[];
  spread_bpm: number | null;
  current: ThresholdValue;
  token: string | null;
}

export interface LthrEstimatesResponse {
  method: "history_v1";
  from_date: string;
  to_date: string;
  bike: LthrHistoryEstimate;
  run: LthrHistoryEstimate;
  swim: LthrHistoryEstimate;
}

export interface ApplyLthrEstimateRequest {
  token: string;
}

export interface EffectiveThresholds {
  ftp: EffectiveFtpThreshold;
  /** Compatibility only. Sport-specific clients should read lthr_by_sport. */
  lthr: ThresholdContexts;
  lthr_by_sport: EffectiveLthrBySport;
}

export interface AthleteProfileResponse {
  has_data: boolean;
  profile: AthleteProfile | null;
  warnings: ThresholdDriftWarning[];
  effective_thresholds: EffectiveThresholds;
}

// --- Sync ---
export type SyncSource = "garmin" | "intervals";

export interface SyncProviderStatus {
  source: SyncSource;
  label: string;
  description: string;
  configured: boolean;
  connection: {
    configured: boolean;
    athlete_id?: string;
    base_url?: string;
  } | null;
}

export interface SyncProvidersResponse {
  recommended_source: SyncSource;
  providers: SyncProviderStatus[];
}

export interface SyncProviderTestResponse {
  ok: boolean;
  source: "intervals";
  calendar_count: number | null;
}

export interface ActivityCoverage {
  canonical_count: number;
  provider_link_counts: Record<SyncSource, number>;
  unattributed_count: number;
  latest_date: string | null;
}

export interface DailyMetricCoverage {
  key: "sleep_duration" | "sleep_score" | "hrv" | "resting_hr" | "steps";
  observed_days: number;
  missing_days: number;
  coverage_pct: number;
  latest_date: string | null;
  source_days: Record<string, number>;
}

export interface DataCoverageResponse {
  window: { days: 30 | 90; start_date: string; end_date: string };
  activities: ActivityCoverage;
  daily_metrics: DailyMetricCoverage[];
}

export interface RecoveryCapture {
  provider: "garmin" | "intervals" | string;
  /** Full UUID: the scientific identity of this capture revision. */
  capture_run_id: string;
  /** Short display id of the sync job, stamped at the job-manager boundary. */
  job_id: string;
  status:
    | "saved_before_load"
    | "saved_too_late"
    | "activity_start_missing"
    | "ineligible"
    | "capture_failed"
    | string;
  /** Stable reason code; never raw exception text. */
  reason: string | null;
  eligibility_status: "eligible" | "ineligible" | string;
  eligibility_reasons: string[];
  /** Null when the capture failed: no fabricated dates for the type's sake. */
  local_date: string | null;
  observed_at_utc: string | null;
  observed_at_local: string | null;
  cutoff_at_utc: string | null;
  snapshot_id: number | null;
  revision: number | null;
  /** Idempotency flag: false means this run reused an existing revision. */
  created: boolean;
  /** Stable code, present only for a failed capture. */
  error: string | null;
}

export interface SyncResult {
  backup?: BackupStatus;
  warning_codes?: string[];
  sync_state?: "succeeded" | "partial" | "running" | "failed" | "idle" | string;
  title: string;
  summary: string;
  severity: "success" | "warning" | "error" | string;
  mode?: "incremental" | "full" | string;
  counts?: { new: number; updated: number; skipped: number };
  notices?: string[];
  /** Issue #562 M4: cleaned post-sync capture verdict (both providers). */
  recovery_capture?: RecoveryCapture | null;
  [key: string]: unknown;
}

export interface SyncProgress {
  percent: number;
  message: string;
  step_text?: string | null;
  stats_message?: string | null;
}

export interface TodaySyncPolicy {
  decision: "due" | "running" | "recent" | "cooldown" | "backoff" | "manual_required" | "disabled" | "unconfigured" | "unavailable";
  source: SyncSource;
  enabled: boolean;
  last_success_at: string | null;
  retry_at: string | null;
}

export interface SyncJobResponse {
  today_sync?: TodaySyncPolicy;
  backup?: BackupStatus;
  warning_codes?: string[];
  job_id: string | null;
  source: "garmin" | "intervals" | null;
  sync_state: "idle" | "running" | "succeeded" | "partial" | "failed" | string;
  status?: string;
  started_at?: string | null;
  finished_at?: string | null;
  days?: number | null;
  progress?: SyncProgress | null;
  result?: SyncResult | null;
  error?: { message?: string } | null;
  reused?: boolean;
  operational_state?: OperationalState;
}

// --- Planning ---
export type EventOutcome = "unspecified" | "did_not_participate" | "participated";

export interface CycleEvent {
  event_key: string;
  outcome: EventOutcome;
  is_ambiguous: boolean;
  date: string | null;
  label: string | null;
  priority: string | null;
}

export interface CycleWeek {
  number: number;
  phase: string | null;
  week_start: string | null;
  weekly_tss: number | null;
  is_historical: boolean;
}

export interface CycleContext {
  state: "no_current" | "scheduled" | "in_progress" | "period_ended" | "closed" | "indeterminate";
  cycle_id: string | null;
  is_selected: boolean;
  current_cycle_id: string | null;
  selection_revision: number;
  cycle_revision: number | null;
  checkpoint_id: number | null;
  start_date: string | null;
  end_date: string | null;
  athlete_day: string;
  athlete_timezone: string;
  is_legacy: boolean;
  has_history: boolean;
  reason_code: string | null;
  allowed_actions: Array<"start_new" | "browse_history" | "close" | "edit_current" | "inspect" | "set_event_outcome">;
  events: CycleEvent[];
  current_week: CycleWeek | null;
  last_week: CycleWeek | null;
}

export interface CycleHistoryResponse {
  cycles: CycleContext[];
}

export interface EventDeclaration {
  event_key: string;
  outcome: EventOutcome;
}

export interface CloseCycleRequest {
  command_id: string;
  confirm: true;
  expected_selection_revision: number;
  expected_cycle_revision: number;
  expected_checkpoint_id: number | null;
  event_outcomes?: EventDeclaration[];
}

export interface SetEventOutcomeRequest extends EventDeclaration {
  command_id: string;
  confirm: true;
  expected_cycle_revision: number;
}

export type ResolveConstraintScopeRequest = {
  command_id: string;
  confirm: true;
  constraint_id: number;
  expected_constraint_fingerprint: string;
} & ({ scope: "athlete"; cycle_id?: null } | { scope: "cycle"; cycle_id: string });

export interface OutcomeChange {
  event_key: string;
  checkpoint_id: number;
  event_snapshot: Record<string, unknown>;
  before: EventOutcome;
  after: EventOutcome;
}

export interface ConstraintScopeChange {
  constraint_id: number;
  before_fingerprint: string;
  after_fingerprint: string;
  scope: "athlete" | "cycle";
  cycle_id: string | null;
}

export interface CycleCommandResult {
  effect: "closed" | "event_outcome_set" | "constraint_scope_resolved";
  cycle_id: string | null;
  cycle_revision: number | null;
  checkpoint_id: number | null;
  selection_revision: number;
  event_outcomes: OutcomeChange[];
  constraint_scope: ConstraintScopeChange | null;
}

export interface CycleCommandResponse {
  backup?: BackupStatus;
  command_id: string;
  kind: "close" | "set_event_outcome" | "resolve_constraint_scope";
  replayed: boolean;
  result: CycleCommandResult;
  current_context: CycleContext;
}

export type CoachConstraintKind =
  | "sick"
  | "unavailable"
  | "forced_rest"
  | "manual_delete"
  | "disabled_plan_day"
  | string;

export interface CoachConstraint {
  cycle_scope?: "athlete" | "cycle" | "unknown" | null;
  cycle_id?: string | null;
  constraint_fingerprint?: string;
  id: number;
  date: string;
  kind: CoachConstraintKind;
  status: "active" | "inactive" | string;
  source: string;
  note?: string | null;
  plan_id?: string | null;
  session_id?: string | null;
  metadata: Record<string, unknown>;
  resolved_at?: string | null;
  created_at?: string | null;
}

export interface PlanningConstraintsResponse {
  count: number;
  constraints: CoachConstraint[];
}

export interface ConstraintApplication {
  applied_count: number;
  protected_dates: string[];
  constraints: Array<{
    date: string;
    constraint_id?: number | null;
    kind?: CoachConstraintKind;
    source?: string;
  }>;
}

export interface PlanningLoadMetrics {
  ctl: number;
  atl: number;
  tsb: number;
  form: string;
  source: "live" | "persisted";
  as_of: string;
  observed_at_utc: string | null;
  snapshot_id: number | null;
  revision: number | null;
  capture_mode: "prospective" | null;
}

export interface PlanningReadinessSnapshot extends ReadinessSnapshot {
  id?: number;
  revision?: number;
  capture_mode?: string;
  local_date?: string;
  as_of_date?: string;
  observed_at_utc?: string;
}

export interface PlanningStatus {
  has_authored_swim?: boolean;
  cycle_context?: CycleContext;
  has_actionable_plan?: boolean;
  metrics: PlanningLoadMetrics;
  readiness_snapshot?: PlanningReadinessSnapshot;
  active_constraint_count?: number;
  active_constraints?: CoachConstraint[];
  has_plan: boolean;
  checkpoint: Record<string, unknown> | null;
  demand?: PlanningDemand;
  demand_options?: PlanningDemand[];
}

export interface PlanScienceAudit {
  state: "available" | "data_gap" | string;
  policy_version: string;
  source: "stored" | "current_policy" | string;
  summary: {
    passed: number;
    attention: number;
    data_gap: number;
    headline: string;
  };
  findings: Array<{
    rule_id: string;
    status: "passed" | "attention" | "data_gap" | string;
    severity: "warning" | "info" | string;
    title: string;
    summary: string;
    recommendation: string;
    affected_dates: string[];
    metrics: Record<string, unknown>;
    evidence: Array<{
      ref_id: string;
      level: string;
      doi: string | null;
      finding: string;
    }>;
  }>;
}

/** Read-only projection of the persisted active checkpoint for Planning M1. */
export interface PlanningOverview {
  entry_load?: EntryLoadAssessment;
  build_readiness?: BuildReadiness;
  cycle_context?: CycleContext;
  has_actionable_plan?: boolean;
  has_plan: boolean;
  goal?: {
    goal_type: string | null;
    distance: string | null;
    planning_mode: string;
    event: { label: string; priority: "A"; date: string | null; confirmed: true } | null;
  };
  timeline?:
    | {
        kind: "event";
        event: { label: string; priority: "A"; date: string | null; confirmed: true } | null;
        days_remaining: number | null;
        weeks_remaining: number | null;
      }
    | { kind: "rolling"; horizon_weeks: number };
  current_week?: { number: number; phase: string | null; week_start: string | null; weekly_tss: number } | null;
  progress?: {
    completed_weeks: number;
    total_weeks: number;
    status: "active" | "completed" | string;
    status_label: string;
  };
  execution?: { state: "available" | "data_gap" | string; label: string; description: string };
  roadmap?: {
    state: "available" | "data_gap" | string;
    reason: string | null;
    horizon_start?: string;
    horizon_end?: string;
    segments: Array<{
      phase: string;
      start_date: string;
      end_date: string;
      duration_days: number;
      start_percent: number;
      end_percent: number;
      is_current: boolean;
    }>;
    events: Array<{
      date: string;
      priority: "A" | "B" | "C";
      label: string;
      confirmed: boolean;
      position_percent: number;
    }>;
    current_marker: { date: string; position_percent: number } | null;
  };
  form_projection?: {
    state: "available" | "data_gap" | string;
    reason: string | null;
    boundary_date: string;
    actual_points: ForecastPoint[];
    forecast_points: ForecastPoint[];
    summary: {
      current_ctl: number;
      peak_projected_ctl: number;
      projected_ctl: number;
      projected_tsb: number;
      target_date: string;
      target_kind: "event" | "horizon_end" | string;
      days_to_goal: number | null;
    } | null;
  };
  availability?: {
    state: "available" | "data_gap" | string;
    reason: string | null;
    available_hours: number | null;
    available_minutes: number | null;
    available_days: string[];
    period: {
      kind: "selected_week" | string;
      week_start: string;
      week_end: string;
    } | null;
    planned_minutes: number | null;
    planned_hours: number | null;
    session_count: number | null;
    daily: {
      state: "available" | "data_gap" | string;
      reason: string | null;
      days: Array<{
        date: string;
        available_minutes: number;
        planned_minutes: number;
        session_count: number;
      }>;
    };
  };
  weekly_target_explanation?: {
    state: "available" | "data_gap" | string;
    reason: string | null;
    rows: WeeklyTargetRow[];
    goal_need_tss: number | null;
    availability_cap_tss: number | null;
    recent_load_tss: number | null;
    base_weekly_tss: number | null;
    final_target_weekly_tss: number | null;
    demand: Pick<PlanningDemand, "level" | "label" | "multiplier"> | null;
  };
  science_audit?: PlanScienceAudit;
  weeks?: Array<{ number: number; week_start: string | null; phase: string | null; weekly_tss: number }>;
}

export interface PlanningDemand {
  level: string;
  label: string;
  multiplier: number;
  description?: string;
}

export interface WeeklyTargetRow {
  key: "goal_need" | "availability_cap" | "recent_load" | "base_weekly_tss" | string;
  label: string;
  value: number;
  unit: string;
  detail: string;
}

export interface WeeklyTargetBreakdown {
  rows: WeeklyTargetRow[];
  availability: Record<string, unknown>;
  recent_load: Record<string, unknown>;
}

export interface PlanningWeeklyTarget {
  target_weekly_tss: number;
  base_weekly_tss?: number;
  final_target_weekly_tss?: number;
  range_min: number;
  range_max: number;
  history: { last_week: number; avg_4: number; best_8: number };
  demand?: PlanningDemand;
  breakdown?: WeeklyTargetBreakdown;
}

export interface TargetPreview {
  goal: { goal_type: string; distance: string };
  weekly_target: PlanningWeeklyTarget;
  breakdown: WeeklyTargetBreakdown;
  demand: PlanningDemand;
  options: PlanningDemand[];
}

/** Read-only expected effect of a demand change on the active plan (M4b). */
export interface DemandPreview {
  has_plan: boolean;
  state: "available" | "data_gap" | string;
  reason: string | null;
  current: {
    level: string;
    label: string;
    multiplier: number;
    final_target_weekly_tss: number;
  } | null;
  preview: {
    level: string;
    label: string;
    multiplier: number;
    final_target_weekly_tss: number;
    delta_weekly_tss: number;
    capped: boolean;
    availability_cap_tss: number;
    goal_need_tss: number;
    recent_load_tss: number;
    base_weekly_tss: number;
    rows: WeeklyTargetRow[];
  } | null;
  base_checkpoint_id: number | null;
  preview_fingerprint: string | null;
}

/** Result of an explicitly confirmed demand change (M4b). */
export interface DemandConfirmResult {
  backup?: BackupStatus;
  applied_checkpoint_id: number;
  base_checkpoint_id: number;
  checkpoint_source: string;
  weekly_target?: PlanningWeeklyTarget;
}

/** Expected selected-cycle CAS for non-build mutations (S2 M3c). */
export interface CycleExpectedRequest {
  expected_cycle_id: string | null;
  expected_cycle_revision: number | null;
  expected_selection_revision: number;
}

export interface CycleRestoreRequest extends CycleExpectedRequest {
  expected_cycle_id: string;
  expected_cycle_revision: number;
  checkpoint_id: number;
  base_checkpoint_id: number;
  action?: "restore_version" | "restore_legacy_version";
}

export interface CycleAdjustmentRequest extends CycleExpectedRequest {
  expected_cycle_id: string;
  expected_cycle_revision: number;
  base_checkpoint_id: number;
  rows: Record<string, unknown>[];
  weeks?: number;
  persist?: boolean;
}

export interface CycleConstraintRequest extends CycleExpectedRequest {
  date: string;
  kind: string;
  base_checkpoint_id: number;
  source?: string;
  note?: string | null;
  plan_id?: string | null;
  session_id?: string | null;
  cycle_scope?: "athlete" | "cycle" | null;
  cycle_id?: string | null;
  metadata?: Record<string, unknown> | null;
  sport?: string | null;
}

export interface CycleRepairDayRequest extends CycleExpectedRequest {
  date: string;
  base_checkpoint_id: number;
  exclude_sports?: string[] | null;
}

/** Result of restoring a saved plan version from history (M4d). */
export interface RestoreHistoryResult {
  backup?: BackupStatus;
  plan_id: string;
  applied_checkpoint_id: number;
  base_checkpoint_id: number;
  checkpoint_source: string;
  restored_from_checkpoint_id: number;
}

/** Read-only build inputs of the active checkpoint for the edit stepper (M4c). */
export interface PlanningEditContext {
  cycle_context?: CycleContext;
  has_plan: boolean;
  state: "available" | "data_gap" | string;
  reason: string | null;
  inputs: {
    goal_type: string;
    distance: string;
    planning_mode: string;
    intent: string;
    focus: string;
    horizon_weeks: number;
    manual_phases: string[];
    events: RaceEvent[];
    event_date: string | null;
    start_week: string | null;
    available_hours: number;
    available_days: string[];
    demand: string;
  } | null;
}

export interface PlanWeek {
  index: number;
  week_start: string;
  phase: string;
  weekly_tss: number;
  capacity_tss: number | null;
  bike: number;
  run: number;
  swim: number;
  /** Explicit race-effort forecast for the week (CTL/ATL model input) — shown
   * separately, never folded into weekly_tss or the discipline buckets. */
  race_forecast_tss?: number | null;
  adjustment_note: string;
}

export interface ForecastPoint {
  date: string;
  ctl: number;
  atl: number;
  tsb: number;
}

export interface RaceEvent {
  date: string;
  priority: "A" | "B" | "C";
  label: string;
  source?: "user" | "intervals_icu" | "legacy_checkpoint" | string;
  source_id?: string;
  category?: string;
  discipline?: "triathlon" | "bike" | "run" | "swim" | null;
  discipline_provenance?: string;
  discipline_confidence?: number;
  priority_provenance?: string;
  confirmed?: boolean;
  requires_confirmation?: boolean;
}

export interface PlanningEventsResponse {
  oldest: string;
  newest: string;
  count: number;
  events: RaceEvent[];
  read_only: true;
}

/** M2 (#271): предложение системы с честным происхождением значения. */
export interface Suggestion<T> {
  value: T;
  /** `derived` — посчитано по истории атлета; `fallback` — данных не хватило. */
  basis: "derived" | "fallback";
}

export interface PlanningProfile {
  planning_mode: "event_goal" | "training_goal" | "manual";
  intent: "maintain" | "develop";
  goal_type: string;
  distance: string;
  available_hours: number;
  available_days: string[];
  horizon_weeks: number;
  source?: string;
  updated_at?: string;
}

export interface PlanningSuggestion {
  planning_mode: Suggestion<PlanningProfile["planning_mode"]>;
  intent: Suggestion<PlanningProfile["intent"]>;
  goal_type: Suggestion<string>;
  distance: Suggestion<string>;
  available_hours: Suggestion<number>;
  available_days: Suggestion<string[]>;
  horizon_weeks: Suggestion<number>;
}

export interface PlanningEventContext {
  has_a_race: boolean;
  events: RaceEvent[];
  a_races: RaceEvent[];
  source: string;
  /** Заполнено, только если Intervals недоступен/не настроен. Отсутствие гонок — не деградация. */
  degraded_reason: string | null;
}

export interface PlanningOnboarding {
  completed: boolean;
  profile: PlanningProfile | null;
  suggested: PlanningSuggestion;
  event_context: PlanningEventContext;
}

export interface RaceMicrocycleState {
  role: string;
  sport: string;
  focus: string;
  tss: number;
}

export interface RaceMicrocycleChange {
  date: string;
  event_date: string;
  priority: "A" | "B" | "C";
  label: string;
  offset: number;
  phase: string;
  before: RaceMicrocycleState;
  after: RaceMicrocycleState;
}

export interface EntryDoseAdjustment {
  date: string;
  kind: "retimed" | "removed_at_entry_limit" | "completed_assignment_retired";
  sport?: EntrySport | "brick" | null;
  session_id?: string | null;
  from_minutes?: number | null;
  to_minutes?: number | null;
  from_role?: string | null;
  to_role?: string | null;
}

export interface PlanComparisonScope { start_date: string; end_date: string; }
export interface PlanComparisonParameters {
  goal_type: string | null; distance: string | null; planning_mode: string | null;
  intent: string | null; focus: string | null; demand: string | null;
  available_hours: number | null; available_days: string[] | null;
  events: RaceEvent[] | null;
}
export interface PlanComparisonSide {
  scope: PlanComparisonScope | null;
  parameters: PlanComparisonParameters;
  total_tss: number | null; peak_tss: number | null;
  schedule_status: "complete" | "partial" | "unavailable";
  reasons: string[];
}
export interface PlanComparisonStep {
  name: string | null; intensity: string | null; segment_kind: string | null;
  duration_seconds: number | null; target: unknown;
}
export interface PlanComparisonSession {
  kind: string | null; sport: string | null; role: string | null;
  focus: string | null; name: string | null; minutes: number | null; tss: number | null;
  transition_minutes: number | null; materialization_status: string | null;
  structure_status: string | null; steps: PlanComparisonStep[] | null;
  legs: PlanComparisonSession[] | null;
}
export interface PlanComparisonDayValue {
  state: "scheduled" | "rest" | "outside" | "unknown";
  phase: string | null; tss: number | null; sessions: PlanComparisonSession[] | null;
}
export interface PlanComparisonDay {
  date: string; change: "added" | "removed" | "changed" | "unchanged" | "unknown";
  before: PlanComparisonDayValue; after: PlanComparisonDayValue;
}
export interface PlanComparisonCounts {
  added: number; removed: number; changed: number; unchanged: number; unknown: number;
}
export interface PlanBuildComparison {
  version: "plan-comparison-v1"; status: "complete" | "partial" | "no_baseline";
  base_checkpoint_id: number | null; base_cycle_id: string | null; base_cycle_revision: number | null;
  before: PlanComparisonSide | null; after: PlanComparisonSide;
  days: PlanComparisonDay[]; counts: PlanComparisonCounts | null; reasons: string[];
}

export interface BuiltPlan {
  backup?: BackupStatus;
  /** Retained historical responses can predate this projection. */
  comparison?: PlanBuildComparison | null;
  entry_adjustments?: EntryDoseAdjustment[] | null;
  plan_id: string | null;
  planning_mode: "event_goal" | "training_goal" | "manual";
  confirmation_required: boolean;
  science_audit: PlanScienceAudit;
  preview: {
    base_checkpoint_id: number;
    events_before: RaceEvent[];
    events_after: RaceEvent[];
    phases_before: string[];
    phases_after: string[];
    weekly_tss_before: number[];
    weekly_tss_after: number[];
    weekly_tss_delta: number;
    total_tss_before?: number;
    total_tss_after?: number;
    microcycle_changes: RaceMicrocycleChange[];
  };
  goal: {
    goal_type: string;
    distance: string;
    event_date: string;
    events: RaceEvent[];
    weeks_to_race: number | null;
    macrocycle_event_date: string;
  };
  event_overlay: {
    rule_version: string;
    protected_dates: string[];
    overlays: Array<{ date: string; priority: "A" | "B" | "C"; label: string; affected_dates: string[] }>;
    microcycle_changes: RaceMicrocycleChange[];
  };
  weekly_target: {
    target_weekly_tss: number;
  } & PlanningWeeklyTarget;
  totals: { peak_tss: number; total_tss: number };
  constraint_application?: ConstraintApplication;
  weeks: PlanWeek[];
  forecast: { points: ForecastPoint[]; final_tsb: number; message: string; input_fingerprint?: string };
}

// Server-owned prepared build; unrelated BuiltPlan producers remain unchanged.
// Recorded exposure and supplied limits; none of these types certify suitability.
export type EntrySport = "bike" | "run" | "swim";
export interface HistoryCoverage {
  status: "unknown" | "partial" | "user_reported_complete";
  start_date?: string | null;
  end_date_exclusive?: string | null;
}
export interface DeclaredEntryDose {
  source: "athlete_declared";
  weekly_minutes: number;
  weekly_sessions: number;
  max_session_minutes: number;
}
export interface InitialDoseLimits {
  bike?: DeclaredEntryDose;
  run?: DeclaredEntryDose;
  swim?: DeclaredEntryDose;
}
export interface EntryWindow {
  start_date: string;
  end_date_exclusive: string;
}
export interface EntryScope {
  start_date: string;
  end_date: string;
}
export interface EntryWeek extends EntryWindow {
  session_count: number;
  eligible_duration_session_count: number;
  observed_minutes: number;
  total_minutes: number | null;
}
export interface EntryTSS {
  total: number | null;
  known_session_count: number;
  unknown_session_count: number;
  methods: string[];
  provenance: "estimated" | "measured" | "mixed" | "unverified";
  coverage: "complete" | "partial" | "missing";
}
export interface SportEntryExposure {
  session_count: number;
  eligible_duration_session_count: number;
  training_days: number;
  observed_minutes: number;
  total_minutes: number | null;
  session_minutes: number[];
  longest_minutes: number | null;
  last_exposure_date: string | null;
  days_since_last: number | null;
  reference_complete: boolean;
  bins: EntryWeek[];
  context: { session_count: number; observed_minutes: number };
  tss: EntryTSS;
}
export interface EntryExposureProfile {
  as_of: string;
  timezone: string;
  window_start: string;
  window_end_exclusive: string;
  context_start: string;
  completeness: {
    status: "unknown" | "partial" | "user_reported_complete";
    source: "unknown" | "user_report";
    claimed_interval: EntryWindow | null;
  };
  sports: { bike: SportEntryExposure; run: SportEntryExposure; swim: SportEntryExposure };
  quality_limits: { code: string; activity_id: string | null; sport: EntrySport | null; field: string | null }[];
}
export interface SourcedEntryLimit {
  source: "observed_reference" | "athlete_declared";
  weekly_minutes: number;
  weekly_sessions: number;
  max_session_minutes: number;
  source_window: EntryWindow | null;
  scope: EntryScope;
  declared_ceiling: DeclaredEntryDose | null;
}
export interface EntryLimits {
  bike?: SourcedEntryLimit;
  run?: SourcedEntryLimit;
  swim?: SourcedEntryLimit;
}
export interface EntryLoadAssessment {
  policy_version: "entry-load-v1" | null;
  status: "supported" | "needs_baseline" | "blocked" | "unassessed";
  can_publish: boolean;
  scope: EntryScope | null;
  profile: EntryExposureProfile | null;
  limits: EntryLimits;
  blockers: { code: string; sport: EntrySport | null; date: string | null; field: string; expected: unknown; observed: unknown }[];
  warnings: { code: string; sport: EntrySport | null; field: string }[];
}

export interface EntryLoadError {
  detail: string;
  code: "entry_dose_required" | "entry_dose_infeasible";
  retryable: boolean;
  entry_load: EntryLoadAssessment;
}

export interface BuildReadinessReason {
  code: "prescription_missing" | "prescription_infeasible" | "target_semantics_unverified" | "load_inconsistent" | "duration_inconsistent" | "availability_exceeded";
  date: string | null;
  session_id: string | null;
  leg_index: number | null;
  field: string;
  expected: unknown;
  observed: unknown;
}

export interface BuildReadiness {
  policy_version: "plan-build-readiness-v1" | null;
  status: "ready" | "blocked" | "unassessed";
  can_confirm: boolean;
  scope: { start_date: string; end_date: string } | null;
  assessed_session_count: number;
  candidate_fingerprint: string | null;
  blockers: BuildReadinessReason[];
  warnings: BuildReadinessReason[];
  training_suitability: "not_assessed";
}

export interface BuildReadinessError {
  detail: string;
  code: "plan_not_ready";
  retryable: boolean;
  build_readiness: BuildReadiness;
}

export interface BuildParameters {
  goal_type: string;
  distance: string;
  event_date: string | null;
  start_week: string;
  planning_mode: "event_goal" | "training_goal" | "manual";
  intent: string;
  focus: string;
  horizon_weeks: number;
  manual_phases: string[] | null;
  events: RaceEvent[];
  available_hours: number;
  available_days: string[];
  demand: string;
  base_checkpoint_id: number;
  history_coverage?: HistoryCoverage | null;
  initial_dose_limits?: InitialDoseLimits | null;
}

export interface BuildConfirmation {
  protocol_version: 1;
  preview_id: string;
  expires_at: string;
  status: "pending" | "applied";
  replayed: boolean;
  is_current: boolean | null;
}

export interface LegacyBuildPreviewResponse extends BuiltPlan {
  build_readiness?: BuildReadiness | null;
  entry_load?: EntryLoadAssessment | null;
  parameters: BuildParameters;
  confirmation: BuildConfirmation;
}

export interface BuildLifecycle {
  action: "start_new" | "edit_current";
  source_cycle_id: string | null;
  target_cycle_id: string;
  base_cycle_revision: number | null;
  base_selection_revision: number;
  base_checkpoint_id: number;
  start_date: string;
  end_date: string;
  closes_cycle_id: string | null;
}

export interface CycleBuildPreviewResponse extends BuiltPlan {
  /** Historical applied receipts may predate readiness; new pending always has it. */
  build_readiness?: BuildReadiness | null;
  entry_load?: EntryLoadAssessment | null;
  parameters: BuildParameters;
  confirmation: BuildConfirmationV2;
  lifecycle: BuildLifecycle;
}

export interface BuildConfirmationV2 {
  protocol_version: 2;
  preview_id: string;
  expires_at: string;
  status: "pending" | "applied";
  replayed: boolean;
  is_current: boolean | null;
}

export type BuildPreviewResponse = LegacyBuildPreviewResponse | CycleBuildPreviewResponse;
export type BuildConfirmResponse = BuildPreviewResponse;
export type BuildPrepareResult = BuildPreviewResponse | BuildReadinessError | EntryLoadError;
export type BuildConfirmResult = BuildConfirmResponse | BuildReadinessError | EntryLoadError;

export interface CycleBuildInputs {
  start_date: string;
  calendar_week_start: string;
  goal_type: string | null;
  distance: string | null;
  intent: string | null;
  planning_mode: string | null;
  focus: string | null;
  horizon_weeks: number | null;
  event_date: string | null;
  events: RaceEvent[];
  manual_phases: string[] | null;
  available_hours: number | null;
  available_days: string[];
  demand: string | null;
}

export interface CycleBuildContext {
  action: "start_new" | "edit_current";
  inputs: CycleBuildInputs;
  input_sources: Record<string, string>;
  cycle_context: CycleContext;
}

export interface CycleBuildLifecycleRequest {
  action: "start_new" | "edit_current";
  base_cycle_id: string | null;
  base_cycle_revision: number | null;
  base_selection_revision: number;
  base_checkpoint_id: number;
  replace_current_cycle: boolean;
  start_date: string;
}

// --- Planning: export ---
export interface WorkoutTarget {
  type?: string;
  unit?: string;
  low?: number;
  high?: number;
  fast?: number;
  slow?: number;
  [key: string]: unknown;
}

export interface WorkoutStep {
  name: string | null;
  intensity: string | null;
  segment_kind?: string | null;
  duration_seconds: number | null;
  target: WorkoutTarget | null;
}

export interface WorkoutLeg {
  leg_index: number | null;
  leg_id: string | null;
  sport: string | null;
  template_name: string | null;
  duration_minutes: number | null;
  target_tss: number | null;
  target_provenance: Record<string, unknown> | null;
  steps: WorkoutStep[];
}

export interface PlanLeafSession {
  session_id: string | null;
  replaces_session_id: string | null;
  sport: string | null;
  sport_label: string | null;
  role: string;
  tss: number;
  duration_minutes: number;
  name: string;
  phase: string;
  kind: string;
  catalog_version: string | null;
  template_key: string | null;
  template_version: number | null;
  template_name: string | null;
  stimulus: string | null;
  fatigue_cost: number[];
  expected_recovery_hours: number | null;
  materialization_status: string | null;
  target_provenance: Record<string, unknown> | null;
  selection_evidence: Record<string, unknown> | null;
  executable: boolean;
  steps: WorkoutStep[];
  legs: WorkoutLeg[];
}

export interface PlanDay {
  index: number;
  date: string;
  sport: string;
  sport_label: string;
  tss: number;
  name: string;
  phase: string;
  kind: string;
  catalog_version: string | null;
  template_key: string | null;
  template_version: number | null;
  template_name: string | null;
  stimulus: string | null;
  fatigue_cost: number[];
  expected_recovery_hours: number | null;
  materialization_status: string | null;
  target_provenance: Record<string, unknown> | null;
  selection_evidence: Record<string, unknown> | null;
  executable: boolean;
  steps: WorkoutStep[];
  legs: WorkoutLeg[];
  sessions: PlanLeafSession[];
}

export interface PlanExport {
  has_plan: boolean;
  goal: { goal_type: string; distance: string } | null;
  days: PlanDay[];
  delivery: {
    configured: boolean;
    athlete_id: string;
    base_url: string;
  };
}

export type WeekByWeekSessionStatus =
  | "planned"
  | "in_progress"
  | "exact"
  | "substituted"
  | "major_deviation"
  | "unknown"
  | "ambiguous"
  | "missed";

export interface WeekByWeekSession extends PlanLeafSession {
  adherence_status: WeekByWeekSessionStatus;
  actual_tss: number | null;
  actual_duration_minutes: number | null;
  actual_activity_ids: string[];
}

export interface WeekByWeekDay {
  index: number | null;
  date: string;
  state: "past" | "current" | "future";
  plan_state: "planned" | "unplanned" | "rest";
  target_tss: number;
  actual_tss: number | null;
  unplanned_tss: number;
  unplanned_activities: ReconActivity[];
  sessions: WeekByWeekSession[];
  events: RaceEvent[];
}

export interface WeekByWeekWeek {
  number: number;
  week_start: string;
  week_end: string;
  state: "past" | "current" | "future";
  is_current: boolean;
  phase: string;
  target_tss: number;
  actual_tss: number | null;
  unplanned_tss: number;
  completion_percent: number | null;
  remaining_tss: number | null;
  adherence: Record<"exact" | "substituted" | "major_deviation" | "ambiguous" | "missed" | "in_progress", number>;
  focus: Array<{ sport: string; role: string; tss: number; name: string }>;
  events: RaceEvent[];
  days: WeekByWeekDay[];
}

export interface WeekByWeekPlan {
  has_plan: boolean;
  state: "available" | "data_gap" | "no_plan" | string;
  as_of?: string;
  reason?: string;
  window?: { returned_weeks: number; total_weeks: number; max_weeks: number };
  chart:
    | []
    | {
        metric: "tss";
        maximum_tss: number;
        weeks: Array<{
          number: number;
          week_start: string;
          phase: string;
          state: "past" | "current" | "future";
          is_current: boolean;
          target_tss: number;
          actual_tss: number | null;
          target_percent: number;
          actual_percent: number | null;
          events: RaceEvent[];
        }>;
      };
  weeks: WeekByWeekWeek[];
  data_quality?: { status?: string; reasons?: string[] };
  authored_swim?: AuthoredSwimAgenda;
}

export interface AuthoredSwimAgenda {
  state: "available" | "unavailable";
  assignments: SwimCalendarRow[];
}

export interface AuthoredSwimFact {
  activity_id: string;
  duration_minutes: number | null;
  tss: number | null;
}

export interface SwimCalendarRow {
  assignment_id: string;
  date: string;
  program_id: string;
  program_revision: number;
  program_fingerprint: string;
  workout_id: string;
  origin: "trainer_authored";
  title: string;
  source_week_label: string | null;
  environment: "pool" | "open_water";
  pool_length_meters: number | null;
  distance_meters: number | null;
  known_distance_meters: number;
  distance_compatibility: "compatible" | "incompatible" | "not_applicable";
  duration_minutes: null;
  tss: null;
  date_review_reason?: string | null;
  fact?: AuthoredSwimFact;
}

export interface GeneratedSwimSession {
  session_id: string;
  date: string;
  title: string;
  duration_minutes: number;
  position: number;
}

export interface SwimCalendarRead {
  cycle_id: string | null;
  checkpoint_id: number | null;
  assignments: SwimCalendarRow[];
  generated_swims: GeneratedSwimSession[];
}

export type SwimCalendarOperation =
  | { kind: "place"; program_id: string; program_revision: number; dates: Record<string, string> }
  | { kind: "move"; assignment_id: string; date: string }
  | { kind: "remove"; assignment_id: string }
  | { kind: "substitute"; assignment_id: string; program_id: string; program_revision: number; workout_id: string }
  | { kind: "rollback"; checkpoint_id: number }
  | { kind: "replace_generated"; session_id: string; date: string; program_id: string; program_revision: number; workout_id: string };

export interface SwimCalendarPreview {
  preview_id: string;
  cycle_id: string;
  base_checkpoint_id: number;
  expires_at: string;
  changes: { before: SwimCalendarRow | null; after: SwimCalendarRow | null }[];
  replacement: { before: GeneratedSwimSession; after: SwimCalendarRow } | null;
  warnings: { date: string; code: "load_uncertain" | "other_sessions_on_day" }[];
}

export interface SwimCalendarReceipt {
  cycle_id: string;
  checkpoint_id: number;
  preview_id: string;
  backup: BackupStatus;
}

export interface SwimDeliveryStep {
  node_id: string;
  rounds: { group_id: string; name: string; number: number; total: number }[];
  cue: string;
  clock: "distance" | "time" | "lap";
  distance_meters: number | null;
  duration_seconds: number | null;
  source_rest_seconds: number[] | null;
  source_rest_breaths: number[] | null;
}

export interface SwimCalendarAssignment {
  assignment_id: string;
  date: string;
  program_id: string;
  program_revision: number;
  program_fingerprint: string;
  workout_id: string;
}

export interface SwimDeliveryPreview {
  preview_id: string;
  checkpoint_id: number;
  cycle_id: string;
  assignment: SwimCalendarAssignment;
  target_date: string;
  title: string;
  pool_length_meters: number;
  distance_meters: number;
  expires_at: string;
  unspecified_last_rest_group_ids: string[];
  steps: SwimDeliveryStep[];
}

export interface SwimDeliveryReceipt {
  preview_id: string;
  assignment_id: string;
  target_date: string;
  status: "provider_verified" | "provider_unverified";
  provider_event_id: number | null;
  device_verified: false;
  reason: string | null;
  step_number: number | null;
  observed_at: string;
}

export interface SwimDeliveryConfirmed extends SwimDeliveryReceipt {
  backup: BackupStatus;
}

export interface SwimDeliveryRead {
  receipt: SwimDeliveryReceipt | null;
}

export interface IntervalsDeliveryResult {
  status: "success" | "calendar_only" | "partial" | "failed" | "not_configured" | "no_plan" | "skipped";
  source: string;
  checkpoint_id: number | null;
  dates: string[];
  provider_event_ids: Array<number | string>;
  desired_count: number;
  executable_count: number;
  calendar_only_count: number;
  target_mismatch_count: number;
  deleted_count: number;
  failed_count: number;
  retryable: boolean;
  error: string | null;
  history_status: "recorded" | "failed";
  history_retryable: boolean;
  history_error: string | null;
}

// --- Dashboard Widgets ---
export interface TrainingScoreSub {
  score: number;
  label: string;
  detail: string;
}

export interface TrainingScoreData {
  total: number;
  label: string;
  fitness: TrainingScoreSub;
  progression: TrainingScoreSub;
  consistency: TrainingScoreSub;
  load_mgmt: TrainingScoreSub;
}

export interface DailyOutlookData {
  text: string;
  tone: "danger" | "warning" | "neutral" | "success";
}

export interface RaceProjectionData {
  event_date: string;
  days_to_race: number;
  projected_ctl: number;
  projected_tsb: number;
  fresh_for_race: boolean;
  status: "on_track" | "behind";
  label: string;
}

export interface DashboardWidgets {
  has_data: boolean;
  readiness_snapshot?: ReadinessSnapshot;
  // Withheld (null) when has_data is false — a fresh/empty account has no
  // CTL/ATL/TSB history, so the API refuses to fabricate a score/outlook.
  training_score: TrainingScoreData | null;
  daily_outlook: DailyOutlookData | null;
  race_projection: RaceProjectionData | null;
}

// --- Planning: evidence reconciliation + future-only rebalance ---
export type MatchStatus = "matched" | "ambiguous" | "unmatched" | "unplanned";
export type PlanAdherence = "exact" | "substituted" | "major_deviation" | "unknown";

export interface CompositeExecutionProjection {
  planned_sports: string[];
  actual_sports: string[];
  structure_match: boolean | null;
  planned_tss: number | null;
  actual_tss: number | null;
  planned_transition_minutes: number | null;
  actual_transition_minutes: number | null;
  transition_delta_minutes: number | null;
}

export interface ReconActivity {
  started_at_utc?: string | null;
  activity_id: string;
  date: string;
  sport: string;
  tss: number;
  duration_minutes: number;
  name: string;
}

export interface ReconRow {
  today_match_token?: string;
  index: number;
  session_id: string;
  date: string;
  name: string;
  sport: string;
  role: string;
  tss: number;
  duration_minutes: number;
  match_status: MatchStatus;
  match_method: string;
  confidence: number;
  evidence: string[];
  adherence: PlanAdherence;
  actual_activity_ids: string[];
  actual_activities: ReconActivity[];
  candidate_activities: ReconActivity[];
  actual_total_tss: number;
  actual_duration_minutes: number;
  composite_execution?: CompositeExecutionProjection | null;
  session_projection?: SessionProjection | null;
}

export interface ReconResponse {
  has_plan: boolean;
  rule_version?: string;
  base_checkpoint_id?: number;
  as_of?: string;
  window?: { start: string; end: string; weeks: number };
  rows: ReconRow[];
  unplanned_activities: ReconActivity[];
  data_quality?: {
    status: "sufficient" | "data_gap";
    planned_session_count: number;
    matched_count: number;
    ambiguous_count: number;
    unmatched_count: number;
    coverage: number;
    reasons: string[];
  };
  metrics?: {
    planned_tss: number;
    matched_actual_tss: number;
    unplanned_tss: number;
    total_actual_tss: number;
    exact_count: number;
    substituted_count: number;
    major_deviation_count: number;
    unknown_count: number;
  };
  provider?: { status: string; activity_count?: number; workout_event_count?: number; error?: string };
}

// --- Planning: canonical single-session projection (#609) ---
export type SessionProjectionStatus =
  | "matched"
  | "partial"
  | "needs_confirmation"
  | "unmatched"
  | "data_gap";

export interface SessionProjectionEvidenceRevision {
  planning_checkpoint_id: number | null;
  match_revision_id: number | null;
  match_revision: number | null;
  feedback_revision_id: number | null;
  feedback_revision: number | null;
  reconciliation_rule_version: string | null;
  as_of: string | null;
  provider_status: string | null;
}

export interface SessionProjectionPlanLeg {
  leg_id: string;
  leg_index: number;
  sport: string;
  duration_minutes: number | null;
  load_tss: number | null;
}

export interface SessionProjectionFactLeg {
  planned_leg_id: string | null;
  leg_index: number | null;
  activity_id: string;
  sport: string;
  duration_minutes: number | null;
  load_tss: number | null;
}

export interface SessionProjection {
  schema_version: "session_projection_v1";
  session_id: string;
  projection_status: SessionProjectionStatus;
  evidence_revision: SessionProjectionEvidenceRevision;
  plan: {
    date: string;
    sport: string;
    role: string;
    name: string;
    duration_minutes: number | null;
    load_tss: number | null;
    legs: SessionProjectionPlanLeg[];
    transition: { planned_minutes: number | null };
  };
  fact: {
    completion_status: "complete" | "incomplete" | "needs_confirmation" | "not_observed";
    actual_activity_ids: string[];
    candidate_activity_ids: string[];
    duration_minutes: number | null;
    load_tss: number | null;
    legs: SessionProjectionFactLeg[];
    transition: { actual_minutes: number | null };
  };
  deviation: {
    adherence: PlanAdherence;
    duration_delta_minutes: number | null;
    load_delta_tss: number | null;
    structure_match: boolean | null;
    transition_delta_minutes: number | null;
  };
  cause: {
    status: "unknown" | "needs_confirmation";
    code: string;
    evidence_refs: string[];
  };
  confidence: {
    status: "confirmed" | "partial_evidence" | "needs_confirmation" | "computed" | "data_gap";
    score: number | null;
    match_status: string;
    match_method: string;
    evidence: string[];
  };
  data_quality: {
    status: "sufficient" | "data_gap";
    reasons: string[];
  };
  load: {
    planned_tss: number | null;
    matched_tss: number | null;
    other_matched_tss: number;
    additional_unmatched_tss: number;
    day_total_tss: number;
  };
}

export interface RebalanceChange {
  index: number;
  date: string;
  session_id: string;
  session_role: string;
  before_tss: number;
  after_tss: number;
  delta_tss: number;
}

export interface RebalancePreview {
  rule_version: string;
  base_checkpoint_id: number;
  as_of: string;
  status: "proposal" | "no_change";
  reason: string;
  preview_fingerprint: string;
  overage_tss?: number;
  reduction_budget_tss: number;
  future_tss_delta: number;
  unused_reduction_tss: number;
  changes: RebalanceChange[];
}

export interface RebalancePreviewResult {
  has_plan: boolean;
  reconciliation: ReconResponse;
  preview: RebalancePreview | null;
}

export interface RebalanceConfirmResult {
  backup?: BackupStatus;
  plan_id: string;
  applied_checkpoint_id: number;
  base_checkpoint_id: number;
  checkpoint_source: "weekly_rebalance";
  preview: RebalancePreview;
}

export interface BikeTssRebalanceChange {
  date: string;
  session_id: string;
  template_key: string;
  session_role: string;
  before_tss: number;
  honest_tss: number;
  after_tss: number;
  delta_tss: number;
  before_duration_minutes: number;
  after_duration_minutes: number;
  delta_duration_minutes: number;
  method: string;
}

export interface BikeTssRebalancePreview {
  rule_version: string;
  base_checkpoint_id: number;
  as_of: string;
  status: "proposal" | "no_change";
  reason: string;
  preview_fingerprint: string;
  changes: BikeTssRebalanceChange[];
  capacity_gaps: Array<Record<string, unknown>>;
  weekly_budget_preserved: boolean;
  time_budget_status: "available" | "data_gap";
  time_budget_reason: string | null;
  time_budget_preserved: boolean;
  time_budget_gaps: Array<Record<string, unknown>>;
  future_tss_delta: number;
  future_duration_delta_minutes: number;
  weekly_before_tss: Record<string, number>;
  weekly_after_tss: Record<string, number>;
  weekly_duration_before_minutes: Record<string, number>;
  weekly_duration_after_minutes: Record<string, number>;
  weekly_duration_budget_minutes: Record<string, number>;
}

export interface BikeTssRebalancePreviewResult {
  has_plan: boolean;
  preview: BikeTssRebalancePreview | null;
}

export interface BikeTssRebalanceConfirmResult {
  backup?: BackupStatus;
  plan_id: string;
  applied_checkpoint_id: number;
  base_checkpoint_id: number;
  checkpoint_source: "bike_tss_rebalance";
  preview: BikeTssRebalancePreview;
}

// Compatibility result for existing Coach `adjust_plan` proposals. The Planning
// Adjust tab uses RebalancePreviewResult/RebalanceConfirmResult instead.
export interface AdjustResult {
  backup?: BackupStatus;
  plan_id: string | null;
  adjustment: {
    status: string;
    label: string;
    missed_sessions: number;
    completion_share: number;
  };
  totals: { peak_tss: number; total_tss: number };
  constraint_application?: ConstraintApplication;
  weeks: PlanWeek[];
  forecast: { points: ForecastPoint[]; final_tsb: number; message: string; input_fingerprint?: string };
}

export interface PlanningHistoryItem {
  cycle_id?: string | null;
  has_authored_swim?: boolean;
  can_restore?: boolean;
  restore_action?: "restore_version" | "restore_legacy_version";
  checkpoint_id: number | null;
  date: string;
  date_label: string;
  type: "reduce" | "swap" | "regenerate" | string;
  type_label: string;
  source: string;
  source_label: string;
  outcome_note: string;
  title: string;
  total_tss: number;
  peak_tss: number;
}

export interface PlanningHistory {
  cycle_context?: CycleContext;
  has_history: boolean;
  items: PlanningHistoryItem[];
}

// --- Экран «Сегодня» (issues #158/#174) -----------------------------------

export type TodayScreenState =
  | "silence"
  | "conflict_actionable"
  | "conflict_unactionable"
  | "data_gap"
  | "no_plan";

export type TodayPrimaryActionKind =
  | "follow_plan"
  | "review_proposal"
  | "inspect_evidence"
  | "sync_or_wait"
  | "open_planning";

export interface DecisionProposalRef {
  id: number | null;
  checkpoint_id: number | null;
  evidence_fingerprint: string | null;
  evidence_revision: number | null;
}

export interface TodayPrimaryAction {
  kind: TodayPrimaryActionKind | string;
  enabled: boolean;
  reason: string;
  proposal_ref?: DecisionProposalRef;
}

/** One rendered readiness driver. The server emits exactly these fields (it is
 *  not the full factor contract: drivers carry no raw_value/baseline). */
export interface TodayReadinessDriver {
  key: string;
  label: string;
  score: number | null;
  evidence: string;
  /** Issue #564: evidence of the intervention channel (deduplicated series). */
  intervention_evidence?: string | null;
  intervention_score_input?: number | null;
  as_of?: string | null;
  observation_as_of?: string | null;
  age_days?: number | null;
  observation_status?: ReadinessObservationStatus | string | null;
  intervention_eligible?: boolean;
  evidence_kind?: ReadinessEvidenceKind | string | null;
  source?: string;
}

export interface TodayReadiness {
  score: number;
  status: string;
  confidence: number | null;
  computed_at?: string | null;
  source_completeness?: number | null;
  drivers: TodayReadinessDriver[];
  factors: ReadinessSnapshotFactor[];
  missing_inputs?: string[];
  tsb: ReadinessLoad | null;
  stale: boolean;
  reason: string | null;
  /** Server-owned freshness verdict: the UI renders it, never recomputes it. */
  is_provisional?: boolean;
  freshness?: ReadinessFreshness | null;
  intervention_score?: number | null;
  intervention_confidence?: number;
  eligible_inputs?: string[];
  ineligible_inputs?: ReadinessIneligibleInput[];
  intervention_blocked_reason?: string | null;
}

export interface TodayLeafSession {
  kind: "single" | "brick_leg";
  session_id?: string | null;
  group_id?: string | null;
  leg_index?: number | null;
  sport: string;
  sport_label: string;
  session_role: string;
  total_tss: number;
  name: string;
  materialized_steps?: WorkoutStep[];
}

export interface TodaySession {
  session_id?: string | null;
  sessions?: TodayLeafSession[];
  date: string;
  name: string;
  role: string;
  role_label: string;
  tss: number;
  sport_label: string;
  is_key: boolean;
  duration_minutes?: number | null;
  phase?: string | null;
  transition_minutes?: number | null;
  kind?: string;
  catalog_version?: string | null;
  template_key?: string | null;
  template_version?: number | null;
  template_name?: string | null;
  stimulus?: string | null;
  fatigue_cost?: number[];
  expected_recovery_hours?: number | null;
  materialization_status?: string | null;
  target_provenance?: Record<string, unknown> | null;
  steps?: WorkoutStep[];
  legs?: WorkoutLeg[];
}

export interface TodayYesterday {
  current_day_rows?: ReconRow[];
  status: "available" | "empty" | "unavailable" | string;
  reason: string | null;
  date: string;
  planned_sessions: number;
  matched_sessions: number;
  adherence: Record<"exact" | "substituted" | "major_deviation" | "unknown", number>;
  planned_tss: number;
  matched_actual_tss: number;
  unplanned_tss: number;
  total_actual_tss: number;
  rows: ReconRow[];
  unplanned_activities: ReconActivity[];
  data_quality: Record<string, unknown>;
  rule_version: string | null;
  base_checkpoint_id: number | null;
  activities: number;
  minutes: number;
  tss: number;
  sports: string[];
}

export interface TodayGateConflict {
  date?: string;
  days_until?: number;
  severity?: string;
  kind?: string;
  session?: Record<string, unknown>;
  evidence?: string[];
}

export interface TodayGate {
  outcome: string | null;
  reason: string | null;
  data_gap: boolean;
  silence: boolean;
  conflicts: TodayGateConflict[];
  sessions_evaluated: Array<Record<string, unknown>>;
  readiness: Record<string, unknown> | null;
  proposal_gap: string | null;
  decision: {
    id: number | null;
    fingerprint: string | null;
    plan_checkpoint_id: number | null;
  };
  forecast_error?: string | null;
}

export interface TodayProposalResolution {
  relation: "current" | "stale" | "resolved" | "none" | "unavailable" | string;
  proposal: CoachProposal | null;
  base_checkpoint_id: number | null;
  active_checkpoint_id: number | null;
  reason: string;
}

export interface TodayForecastPrediction {
  id: number;
  target_key: string;
  revision: number;
  rule_version: string;
  target_date: string;
  plan_checkpoint_id: number;
  plan_session_index: number;
  planned_session: {
    date: string;
    index: number;
    role: string;
    sport: string;
    tss: number;
    duration_minutes: number | null;
  };
  prediction_pct: number;
  prediction_band: string;
  evidence: string[];
  status: string;
  created_at: string;
}

export interface TodayForecast {
  mode: "shadow";
  affects_decision: false;
  relation: "current_checkpoint" | "stale_checkpoint" | "none" | "unavailable" | string;
  prediction: TodayForecastPrediction | null;
  session_id: string | null;
  target_time_provenance: "date_only" | string;
  prestart_status: string;
  error: string | null;
}

export interface SessionFeedbackRecord {
  id: number;
  fingerprint: string;
  target_key: string;
  revision: number;
  supersedes_feedback_id: number | null;
  session_id: string;
  parent_session_id: string | null;
  match_revision_id: number | null;
  actual_activity_ids: string[];
  completion_status: string;
  completion_pct: number | null;
  session_rpe_1_10: number | null;
  quality_rating_1_5: number | null;
  note: string | null;
  source: "user_web" | "admin_resolve" | string;
  provenance_label: "athlete-entered" | "admin-entered" | string;
  session_end_at_utc: string | null;
  session_end_provenance: string;
  status: "active" | "tombstone" | string;
  rule_version: string;
  submitted_at: string;
  created_at: string;
}

export interface ComparableSessionProjection {
  status: "available" | "data_gap" | string;
  reason_code?: string | null;
  rule_version: string;
  target: {
    activity_id?: string | null;
    date?: string | null;
    sport?: string | null;
    stimulus_family?: string | null;
    duration_minutes?: number | null;
    tss?: number | null;
    tss_per_hour?: number | null;
    sport_metric?: Record<string, unknown> | null;
  } | null;
  comparator: {
    activity_id?: string | null;
    date?: string | null;
    sport?: string | null;
    stimulus_family?: string | null;
    duration_minutes?: number | null;
    tss?: number | null;
    tss_per_hour?: number | null;
    sport_metric?: Record<string, unknown> | null;
  } | null;
  similarity: {
    score: number;
    evidence: Array<Record<string, unknown>>;
  } | null;
  comparison: {
    duration_minutes_delta: number;
    tss_delta: number;
    overall_intensity_tss_per_hour_delta: number;
    sport_metric: Record<string, unknown> | null;
    subjective_evidence: Record<string, unknown>;
  } | null;
  candidate_counts?: Record<string, number>;
  guardrails: {
    one_comparison_only: true | boolean;
    trend_claim_allowed: false | boolean;
    causal_claim_allowed: false | boolean;
  };
}

export interface SessionFeedbackPrompt {
  prompt_fingerprint: string;
  session_id: string;
  parent_session_id: string | null;
  date: string;
  name: string;
  role: string;
  planned_sport: string;
  kind: "single" | "composite" | string;
  state:
    | "not_eligible"
    | "pending_match"
    | "ready"
    | "submitted"
    | "superseded"
    | "dismissed"
    | string;
  reason: string;
  capture_mode?: "immediate" | "fallback" | string;
  is_primary: boolean;
  match_status: string;
  match_method: string;
  match_confidence: number;
  adherence: string;
  actual_activity_ids: string[];
  actual_activities: ReconActivity[];
  session_end_at_utc: string | null;
  session_end_provenance: string;
  allowed_completion_statuses: string[];
  feedback: SessionFeedbackRecord | null;
  provenance_label: string | null;
  comparison?: ComparableSessionProjection | null;
  composite_execution?: CompositeExecutionProjection | null;
}

export interface TodayFeedback {
  status: "available" | "unavailable" | string;
  reason?: string | null;
  rule_version: string | null;
  prompts: SessionFeedbackPrompt[];
  primary: SessionFeedbackPrompt | null;
  metrics: {
    eligible?: number;
    submitted?: number;
    dismissed?: number;
    pending_match?: number;
  };
}

export interface SessionFeedbackHistoryResponse {
  session_id: string;
  history: SessionFeedbackRecord[];
  current: SessionFeedbackRecord | null;
  evaluations: Array<Record<string, unknown>>;
}

export interface TodayBriefing {
  frequency: "daily" | "conflicts_only" | string;
  is_quiet_day: boolean;
}

export interface TodayDecisionSessionFact {
  session_id: string | null;
  projection_status: string;
  completion_status: string;
  plan: Record<string, unknown>;
  actual: {
    activity_ids: string[];
    load_tss: number | null;
    legs: Array<Record<string, unknown>>;
    transition: Record<string, unknown> | null;
  };
  deviation: Record<string, unknown>;
  cause: Record<string, unknown>;
  evidence_revision: Record<string, unknown>;
}

export interface TodayDecisionStory {
  schema_version: "today_decision_story_v1" | string;
  date: string;
  fact: {
    sessions?: TodayDecisionSessionFact[];
    session_id: string | null;
    projection_status: string;
    completion_status: string;
    plan: Record<string, unknown>;
    actual: {
      activity_ids: string[];
      load_tss: number | null;
      legs: Array<Record<string, unknown>>;
      transition: Record<string, unknown> | null;
    };
    deviation: Record<string, unknown>;
    cause: Record<string, unknown>;
    evidence_revision: Record<string, unknown>;
  };
  interpretation: {
    status: string;
    summary: string;
    caveat: string | null;
    rule_versions: Record<string, unknown>;
  };
  recommendation: { kind: string; summary: string; rule_version?: string };
  next_action: {
    kind: string;
    summary: string;
    enabled: boolean;
    changes_plan: boolean;
    clearance_claim: false;
    caveat?: string;
    proposal_ref?: DecisionProposalRef;
  };
  evidence: Array<Record<string, unknown>>;
}

export interface TodayResponse {
  cycle_context?: CycleContext;
  has_actionable_plan?: boolean;
  decision_story: TodayDecisionStory;
  subjective_wellness?: SubjectiveWellness | null;
  snapshot_version: "today_decision_snapshot_v2" | string;
  date: string;
  state: TodayScreenState | string;
  reason: string;
  primary_action: TodayPrimaryAction;
  readiness: TodayReadiness | null;
  readiness_source: string;
  session: TodaySession | null;
  authored_swim?: AuthoredSwimAgenda;
  authored_swim_review_dates?: string[];
  device_sync_hint?: { reason: string; at: string } | null;
  gate: TodayGate;
  briefing: TodayBriefing;
  proposal: TodayProposalResolution;
  forecast: TodayForecast;
  pending_proposal: CoachProposal | null;
  yesterday: TodayYesterday;
  feedback: TodayFeedback;
  loop_outcome: string | null;
  provenance: Record<string, unknown>;
  operational_state?: OperationalState;
}

// --- Prospective personal recovery analytics (shadow-only) ---
export type RecoveryMaturity =
  | "collection_only"
  | "early_signal"
  | "exploratory"
  | "shadow_pattern";

export interface RecoveryCurvePoint {
  day: 1 | 2 | 3;
  n_observed: number;
  missing: number;
  median: number | null;
  q1: number | null;
  q3: number | null;
  interval: { low: number; high: number } | null;
}

export interface RecoveryCohort {
  cohort_id: string;
  dimensions: {
    stimulus_family: string;
    sport: string;
    load_bucket: string;
    adherence: string;
  };
  n: number;
  distinct_weeks: number;
  maturity: RecoveryMaturity;
  publishable: boolean;
  points: RecoveryCurvePoint[];
  last_observation: string | null;
  rpe_overlays: Record<
    "low" | "moderate" | "high",
    {
      n: number;
      distinct_weeks: number;
      maturity: RecoveryMaturity;
      publishable: boolean;
      points: RecoveryCurvePoint[];
    }
  >;
  included_episode_ids: number[];
}

export interface RecoveryAnalyticsResponse {
  rule_version: string;
  bootstrap_rule_version: string;
  capture_mode: "prospective";
  maturity: RecoveryMaturity;
  generated_at: string | null;
  coverage: {
    total_latest: number;
    eligible: number;
    maturing: number;
    excluded: number;
    backfilled_excluded: number;
    exclusion_counts: Record<string, number>;
  };
  snapshot_coverage: {
    total: number;
    eligible: number;
    ineligible: number;
    distinct_days: number;
  };
  registry: RecoveryCohort[];
  guardrails: {
    shadow_mode: true;
    affects_decisions: false;
    provider_writeback: false;
    causal_claim: false;
    message: string;
  };
}

export type AdherenceDayStatus =
  | "exact"
  | "substituted"
  | "major_deviation"
  | "missed"
  | "unknown"
  | "unplanned"
  | "rest"
  | "pending";

export interface AdherenceDay {
  date: string;
  status: AdherenceDayStatus;
  planned_tss: number;
  matched_actual_tss: number;
  unplanned_tss: number;
  actual_tss: number;
}

export interface AdherenceWeek {
  week_start: string;
  planned_sessions: number;
  matched_sessions: number;
  adherence: Record<string, number>;
  planned_tss: number;
  actual_tss: number;
  unplanned_tss: number;
  missed_key_sessions: { date: string; sport: string; role: string }[];
}

export interface AdherenceRibbonResponse {
  has_plan: boolean;
  weeks: AdherenceWeek[];
  days: AdherenceDay[];
  weeks_requested: number;
  rule_version?: string;
  ribbon_rule_version?: string;
  data_quality?: Record<string, unknown>;
}

export interface SessionFeedbackMutationResponse {
  feedback: SessionFeedbackRecord;
  backup: BackupStatus;
}

// M1 (#761): immutable trainer-authored swim library. No planner/provider payload.
export interface SwimSubjectiveEffort {
  kind: "subjective";
  start_percent: number;
  end_percent: number;
}

export interface SwimProgramSwimStep {
  kind: "swim";
  id: string;
  name: string;
  distance_meters: number;
  instructions: string;
  stroke: "freestyle" | "backstroke" | "breaststroke" | "butterfly" | "mixed" | "drill" | "unspecified";
  equipment: ("fins" | "pull_buoy" | "kickboard" | "paddles" | "snorkel" | "other")[];
  effort: SwimSubjectiveEffort | null;
}

export interface SwimProgramRestStep {
  kind: "rest";
  id: string;
  mode: "fixed" | "approximate" | "open";
  seconds: number | null;
  breaths: number | null;
  instructions: string;
}

export interface SwimProgramGroup {
  kind: "group";
  id: string;
  name: string;
  repetitions: number;
  steps: SwimProgramNode[];
  instructions: string;
  last_rest: "include" | "omit" | "unspecified";
  effort: SwimSubjectiveEffort | null;
}

export type SwimProgramNode = SwimProgramSwimStep | SwimProgramRestStep | SwimProgramGroup;

export interface SwimProgramWorkout {
  id: string;
  title: string;
  environment: "pool" | "open_water";
  pool_length_meters: number | null;
  steps: SwimProgramNode[];
}

export interface SwimProgramDocument {
  schema_version: 1;
  origin: "trainer_authored";
  id: string;
  title: string;
  source_text: string;
  source_week_label: string | null;
  source_label: string | null;
  workouts: SwimProgramWorkout[];
}

export interface SwimProgramSummary {
  distance_meters: number;
  duration_seconds: null;
  tss: null;
  workouts: {
    workout_id: string;
    distance_meters: number;
    compatibility: "compatible" | "incompatible" | "not_applicable";
  }[];
  warnings: {
    code: "pool_distance_not_multiple" | "last_rest_unspecified";
    workout_id: string;
    node_id: string;
  }[];
}

export interface SwimProgramPreviewRequest {
  document: SwimProgramDocument;
  base_revision: number;
}

export interface SwimProgramConfirmRequest {
  preview_id: string;
  confirm: true;
}

export interface SwimProgramPreviewResponse {
  preview_id: string;
  base_revision: number;
  document: SwimProgramDocument;
  summary: SwimProgramSummary;
  fingerprint: string;
  expires_at: string;
}

export interface SwimProgramVersionResponse {
  program_id: string;
  revision: number;
  document: SwimProgramDocument;
  summary: SwimProgramSummary;
  fingerprint: string;
  confirmed_at: string;
}

export interface SwimProgramListResponse {
  items: {
    program_id: string;
    revision: number;
    title: string;
    source_week_label: string | null;
    workout_count: number;
    schema_version: 1 | 2;
    distance_meters: number | null;
    known_distance_meters: number;
    updated_at: string;
  }[];
}

// M2A (#767): private technique definitions, independent of assignment dose.
export interface SwimExerciseVideoCue {
  source_label: string;
  start_seconds: number;
  end_seconds: number;
}

export interface SwimExerciseDocument {
  schema_version: 1;
  id: string;
  name: string;
  variant: string;
  aliases: string[];
  instructions: string;
  stroke: "freestyle" | "backstroke" | "breaststroke" | "butterfly" | "mixed" | "drill" | "unspecified";
  equipment: ("fins" | "pull_buoy" | "kickboard" | "paddles" | "snorkel" | "other")[];
  environments: ("pool" | "open_water")[];
  source_label: string | null;
  source_text: string | null;
  video_cues: SwimExerciseVideoCue[];
}

export interface SwimExercisePreviewRequest {
  document: SwimExerciseDocument;
}

export interface SwimExercisePreviewResponse {
  document: SwimExerciseDocument;
  fingerprint: string;
}

export interface SwimExerciseConfirmRequest {
  document: SwimExerciseDocument;
  fingerprint: string;
  base_revision: number;
  request_id: string;
  confirm: true;
}

export interface SwimExerciseVersionResponse {
  exercise_id: string;
  revision: number;
  document: SwimExerciseDocument;
  fingerprint: string;
  confirmed_at: string;
}

export interface SwimExerciseListResponse {
  items: SwimExerciseVersionResponse[];
}

export interface SwimExerciseResolveRequest {
  exercise_id: string;
  revision: number;
  node_id: string;
  distance_meters: number;
  instructions?: string;
}

export interface SwimExerciseResolveResponse {
  exercise: SwimExerciseVersionResponse;
  step: SwimProgramSwimStep;
}

// M2B (#769): retained source and bounded rich prescription drafts.
export interface SwimSourceSpan { start: number; end: number }
export interface SwimIntegerRange { minimum: number; maximum: number }
export interface SwimSubjectiveEffortV2 extends SwimSubjectiveEffort {
  scope: "within_node" | "across_repetitions";
}
export type SwimQuantity =
  | { kind: "distance"; meters: number }
  | { kind: "duration"; seconds: number }
  | { kind: "attempts"; count: SwimIntegerRange; distance_hint_meters?: number | null }
  | { kind: "open" };
export type SwimRepeat =
  | { kind: "count"; count: SwimIntegerRange }
  | { kind: "time"; seconds: number; finish: "timer" | "current_cycle" };

export interface SwimV2SwimInput {
  kind: "swim";
  id: string;
  name: string;
  quantity: SwimQuantity;
  instructions?: string;
  source_spans?: SwimSourceSpan[];
  stroke?: SwimProgramSwimStep["stroke"];
  equipment?: SwimProgramSwimStep["equipment"];
  effort?: SwimSubjectiveEffortV2 | null;
}
export interface SwimV2SwimStep extends SwimV2SwimInput {
  instructions: string;
  source_spans: SwimSourceSpan[];
  stroke: SwimProgramSwimStep["stroke"];
  equipment: SwimProgramSwimStep["equipment"];
  effort: SwimSubjectiveEffortV2 | null;
}
export interface SwimV2RestInput {
  kind: "rest";
  id: string;
  mode: "fixed" | "approximate" | "open";
  seconds?: SwimIntegerRange | null;
  breaths?: SwimIntegerRange | null;
  instructions?: string;
  source_spans?: SwimSourceSpan[];
}
export interface SwimV2RestStep extends SwimV2RestInput {
  seconds: SwimIntegerRange | null;
  breaths: SwimIntegerRange | null;
  instructions: string;
  source_spans: SwimSourceSpan[];
}
export interface SwimV2GroupInput {
  kind: "group";
  id: string;
  name: string;
  repeat: SwimRepeat;
  steps: SwimV2NodeInput[];
  instructions?: string;
  source_spans?: SwimSourceSpan[];
  last_rest?: "include" | "omit" | "unspecified";
  effort?: SwimSubjectiveEffortV2 | null;
}
export interface SwimV2Group extends SwimV2GroupInput {
  steps: SwimV2Node[];
  instructions: string;
  source_spans: SwimSourceSpan[];
  last_rest: "include" | "omit" | "unspecified";
  effort: SwimSubjectiveEffortV2 | null;
}
export interface SwimV2UnresolvedInput {
  kind: "unresolved";
  id: string;
  instructions: string;
  question: string;
  source_spans?: SwimSourceSpan[];
}
export interface SwimV2Unresolved extends SwimV2UnresolvedInput {
  source_spans: SwimSourceSpan[];
}
export type SwimV2NodeInput = SwimV2SwimInput | SwimV2RestInput | SwimV2GroupInput | SwimV2UnresolvedInput;
export type SwimV2Node = SwimV2SwimStep | SwimV2RestStep | SwimV2Group | SwimV2Unresolved;

export interface SwimV2WorkoutInput {
  id: string;
  title: string;
  environment: "pool" | "open_water";
  pool_length_meters?: number | null;
  source_spans?: SwimSourceSpan[];
  steps: SwimV2NodeInput[];
}
export interface SwimV2Workout extends SwimV2WorkoutInput {
  pool_length_meters: number | null;
  source_spans: SwimSourceSpan[];
  steps: SwimV2Node[];
}
export interface SwimExerciseReference {
  node_id: string;
  exercise_id: string;
  revision: number;
}
export interface SwimExerciseBinding extends SwimExerciseReference {
  fingerprint: string;
  document: SwimExerciseDocument;
}
export interface SwimProgramDocumentV2 {
  schema_version: 2;
  origin: "trainer_authored";
  id: string;
  title: string;
  source_id: string;
  source_text: string;
  source_sha256: string;
  source_spans: SwimSourceSpan[];
  source_week_label: string | null;
  source_label: string | null;
  workouts: SwimV2Workout[];
  exercise_bindings: SwimExerciseBinding[];
}
export interface SwimProgramSummaryV2 {
  distance_meters: number | null;
  known_distance_meters: number;
  duration_seconds: null;
  tss: null;
  workouts: {
    workout_id: string;
    distance_meters: number | null;
    known_distance_meters: number;
    compatibility: "compatible" | "incompatible" | "not_applicable";
  }[];
  warnings: {
    code: "pool_distance_not_multiple" | "last_rest_unspecified" | "exercise_environment_mismatch" | "unresolved_source" | "source_not_covered";
    workout_id: string | null;
    node_id: string | null;
  }[];
  source_gaps: SwimSourceSpan[];
}
export interface SwimProgramVersionResponseV2 {
  program_id: string;
  revision: number;
  document: SwimProgramDocumentV2;
  summary: SwimProgramSummaryV2;
  fingerprint: string;
  confirmed_at: string;
}
export type SwimProgramAnyVersionResponse = SwimProgramVersionResponse | SwimProgramVersionResponseV2;
export interface SwimSourceAcknowledgement { span: SwimSourceSpan; reason: string }
export interface SwimImportCaptureRequest {
  source_text: string;
  request_id: string;
  source_label?: string | null;
  source_week_label?: string | null;
}
export interface SwimImportDraftResponse {
  archived: boolean;
  import_id: string;
  program_id: string;
  source_text: string;
  source_sha256: string;
  source_label: string | null;
  source_week_label: string | null;
  revision: number;
  document: SwimProgramDocumentV2 | null;
  summary: SwimProgramSummaryV2 | null;
  acknowledgements: SwimSourceAcknowledgement[];
  fingerprint: string;
  actor: "user" | "coach";
  updated_at: string;
}
export interface SwimImportListResponse { items: SwimImportDraftResponse[] }
export interface SwimImportLifecycleRequest {
  expected_revision: number;
  request_id: string;
  action: "archive" | "restore" | "delete";
}
export interface SwimImportLifecycleResponse {
  import_id: string;
  revision: number;
  state: "active" | "archived" | "deleted";
}
export interface SwimImportReparseRequest {
  expected_revision: number;
  request_id: string;
  message: string;
  chat_id?: string | null;
}
export interface SwimImportReparseResponse {
  import_id: string;
  revision: number;
  chat_id: string;
  message: string;
  candidate_id: string | null;
  document: SwimProgramDocumentV2 | null;
  summary: SwimProgramSummaryV2 | null;
}
export interface SwimImportReparseConfirmRequest {
  expected_revision: number;
  request_id: string;
  candidate_id: string;
}
export interface SwimImportParseRequest {
  expected_revision: number;
  request_id: string;
  content: {
    title: string;
    source_spans?: SwimSourceSpan[];
    workouts: SwimV2WorkoutInput[];
    exercise_references?: SwimExerciseReference[];
  };
}
export type SwimImportPatchOperation =
  | { op: "set_rest"; node_id: string; mode: "fixed" | "approximate" | "open"; seconds?: SwimIntegerRange | null; breaths?: SwimIntegerRange | null }
  | { op: "set_quantity"; node_id: string; quantity: SwimQuantity }
  | { op: "set_instructions"; node_id: string; instructions: string }
  | { op: "set_repeat"; node_id: string; repeat: SwimRepeat }
  | { op: "set_title"; title: string; workout_id?: string | null }
  | { op: "set_context"; workout_id: string; environment: "pool" | "open_water"; pool_length_meters?: number | null }
  | { op: "set_binding"; node_id: string; reference: SwimExerciseReference | null }
  | { op: "add_node"; parent_id: string; index: number; node: SwimV2NodeInput }
  | { op: "remove_node"; node_id: string }
  | { op: "move_node"; node_id: string; parent_id: string; index: number }
  | { op: "replace_node" | "resolve_node"; node_id: string; node: SwimV2NodeInput }
  | { op: "acknowledge_source"; span: SwimSourceSpan; reason: string };
export interface SwimImportPatchRequest {
  expected_revision: number;
  request_id: string;
  operation: SwimImportPatchOperation;
}
export interface SwimImportPreviewRequest {
  draft_revision: number;
  base_library_revision: number;
  request_id: string;
}
export interface SwimImportPreviewResponse {
  preview_id: string;
  base_revision: number;
  document: SwimProgramDocumentV2;
  summary: SwimProgramSummaryV2;
  fingerprint: string;
  expires_at: string;
  import_id: string;
  draft_revision: number;
}

// M2C (#771): import-only Coach authority; an update is always a draft.
export interface SwimCoachTurnRequest {
  intent?: "dialogue" | "parse";
  message: string;
  import_id: string;
  expected_revision: number;
  request_id: string;
  chat_id?: string | null;
  provider?: string | null;
}
export type SwimCoachToolName = "get_swim_import" | "search_swim_exercises" | "get_swim_exercise" | "get_swim_program" | "parse_swim_import" | "patch_swim_import" | "ask_swim_import_question" | "unsupported";
export type SwimCoachEvent =
  | { type: "meta"; chat_id: string; import_id: string }
  | { type: "tool_call"; name: string; tool_name: SwimCoachToolName; status: "done" | "error"; native: true }
  | { type: "swim_import"; import_id: string; revision: number; status: "draft" | "unparsed" | "error"; code: string | null; library_saved: false; readback_status: "current" | "unavailable" }
  | { type: "token"; content: string }
  | { type: "done"; chat_id: string; import_id: string; revision: number; readback_status: "current" | "unavailable" };

export interface GarminSwimLeaf {
  type: "main" | "rest";
  description: string;
  distance_meters: number | null;
  duration_seconds: number | null;
  until_lap_press: boolean;
  stroke: string | null;
  drill: string | null;
  equipment: string | null;
}

export interface GarminSwimGroup {
  type: "repeat";
  repetitions: number;
  skip_last_rest: boolean;
  steps: GarminSwimLeaf[];
}

export interface GarminSwimRestDraft {
  import_id: string;
  revision: number;
}

export interface GarminSwimLastRestTarget {
  assignment_id: string;
  checkpoint_id: number;
  program_id: string;
  program_revision: number;
  workout_id: string;
  group_id: string;
  draft: GarminSwimRestDraft | null;
}

export interface GarminSwimLastRestError {
  detail: string;
  code: "garmin_last_rest_unspecified";
  retryable: false;
  last_rest: GarminSwimLastRestTarget;
}

export interface GarminSwimPreview {
  preview_id: string;
  checkpoint_id: number;
  assignment: SwimCalendarAssignment;
  expires_at: string;
  name: string;
  pool_length_meters: number;
  schedule_date: string;
  steps: (GarminSwimLeaf | GarminSwimGroup)[];
  distance_meters: number;
  fixed_rest_count: number;
  fixed_rest_seconds: number;
  lap_rest_count: number;
}

export interface GarminSwimReceipt {
  preview_id: string;
  assignment_id: string;
  target_date: string;
  status: "scheduled" | "workout_verified" | "uploaded_unverified" | "uncertain";
  workout_id: number | null;
  workout_url: string | null;
  workout_verified: boolean;
  calendar_verified: boolean;
  device_verified: false;
}

export interface GarminSwimConfirmed extends GarminSwimReceipt {
  backup: BackupStatus;
}

export interface GarminSwimRead {
  enabled: boolean;
  receipt: GarminSwimReceipt | null;
  previous_delivery: { program_revision: number; name: string } | null;
  verification_target_date: string | null;
}

export interface GarminSwimDateVerification {
  status: "confirmed" | "original" | "unconfirmed" | "unavailable" | "stale";
}

// Standalone run prescription v1. Numeric fields are safe integers.
// Stops, pace, repeats, estimates and revisions are positive. Base is 0..MAX_SAFE_INTEGER-1.
export interface RunStep {
  id: string;
  name: string;
  segment_kind: "warmup" | "work" | "recovery" | "cooldown";
  repeat_index: number | null;
  stop:
    | { kind: "time"; value: number; unit: "s" }
    | { kind: "distance"; value: number; unit: "m" };
  target: { type: "pace"; fast: number; slow: number; unit: "seconds_per_km" };
  estimated_duration: { seconds: number; source: "provided" } | null;
}

export interface RunPrescriptionDocument {
  schema_version: 1;
  id: string;
  sport: "run";
  title: string;
  steps: RunStep[];
}

export interface RunPrescriptionPreviewRequest {
  document: Omit<RunPrescriptionDocument, "steps"> & {
    steps: (Omit<RunStep, "estimated_duration"> & {
      estimated_duration?: RunStep["estimated_duration"];
    })[];
  };
  base_revision: number;
}

export interface RunPrescriptionConfirmRequest {
  preview_id: string;
  confirm: true;
}

export interface RunPrescriptionPreviewResponse {
  preview_id: string;
  document: RunPrescriptionDocument;
  fingerprint: string;
  base_revision: number;
  expires_at: string;
}

export interface RunPrescriptionVersion {
  id: string;
  revision: number;
  preview_id: string;
  document: RunPrescriptionDocument;
  fingerprint: string;
  confirmed_at: string;
}

export interface RunPrescriptionIntervals {
  format: "intervals_workout_text_v1";
  type: "Run";
  description: string;
  fingerprint: string;
}
