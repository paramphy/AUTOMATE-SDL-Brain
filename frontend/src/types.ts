export type CandidateCounts = {
  total: number
  completed: number
  running: number
  failed: number
  skipped: number
  not_started: number
}

export type ActiveLearningConfig = {
  candidate_id_column: string
  experiment_status_column: string
  parameter_columns: string[]
  outcome_columns: string[]
  batch_size: number
  minimum_observations_per_metric: number
  poll_interval_seconds: number
}

export type ModelOutcome = {
  observations: number
  mean_posterior_sd_standardized: number
  baseline_posterior_sd_standardized: number
  uncertainty_reduction_fraction: number
}

export type ModelStatus = {
  type?: string
  acquisition_function?: string
  outcomes?: Record<string, ModelOutcome>
  observations?: Record<string, number>
  minimum_observations_per_metric?: number
  active_parameters?: string[]
  fixed_parameters?: string[]
}

export type HistoryPoint = {
  iteration: number
  completed_experiments: number
  global_mean_posterior_sd_standardized: number
  global_uncertainty_reduction_fraction: number
  outcomes?: Record<string, number>
}

export type WorkerStatus = {
  state?: string
  phase?: string
  iteration?: number
  message?: string
  last_error?: string | null
  last_updated?: string
  counts?: Record<string, number>
  model?: ModelStatus
  convergence?: {
    status?: string
    plateau_candidate?: boolean
    global_uncertainty_reduction_fraction?: number
    interpretation?: string
  }
  history?: HistoryPoint[]
  last_recommendations?: Record<string, unknown>[]
  ax_completed_trials?: number
}

export type CandidateRow = Record<string, string | number | null | undefined>

export type RecommendationRow = Record<string, string | number | null | undefined> & {
  iteration?: number
  batch_order?: number
  recommendation_status?: string
  combined_acquisition_score?: number
}

export type CampaignSummary = {
  campaign_id?: string | null
  source_campaign_id?: string | null
  total_candidates: number
  selected_indices: number[]
  converged: boolean
}

export type DashboardPayload = {
  config: ActiveLearningConfig
  workspace: string
  campaign_path: string
  campaign_valid: boolean
  campaign_error: string
  experimental_data_path: string
  experiment_index_path: string
  campaign: CampaignSummary
  recommendations_exists: boolean
  counts: CandidateCounts
  status: WorkerStatus
  history: HistoryPoint[]
  worker_alive: boolean
  candidate_rows: CandidateRow[]
  candidate_rows_truncated: boolean
  recommendations: RecommendationRow[]
  recommendation_total: number
  worker_logs: string[]
  last_updated: string
}

export type PageResult<T> = {
  rows: T[]
  offset: number
  limit: number
  total: number
}
