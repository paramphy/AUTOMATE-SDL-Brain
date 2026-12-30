import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import {
  Activity,
  AlertCircle,
  ArrowDownToLine,
  BrainCircuit,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  CircleDot,
  Clock3,
  Database,
  FlaskConical,
  FolderOpen,
  Gauge,
  LayoutDashboard,
  LoaderCircle,
  Pause,
  Play,
  RefreshCw,
  Server,
  Square,
  Table2,
  Target,
  TerminalSquare,
  TrendingDown,
  Workflow,
  XCircle,
  Zap,
} from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from 'recharts'
import { api } from './api'
import type {
  CandidateRow,
  DashboardPayload,
  HistoryPoint,
  PageResult,
  RecommendationRow,
} from './types'

type Section = 'overview' | 'candidates' | 'recommendations' | 'model' | 'logs'

const NAV_ITEMS: { id: Section; label: string; icon: typeof LayoutDashboard; group: string }[] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard, group: 'WORKSPACE' },
  { id: 'candidates', label: 'Candidate pool', icon: Table2, group: 'WORKSPACE' },
  { id: 'recommendations', label: 'Recommendations', icon: Target, group: 'WORKSPACE' },
  { id: 'model', label: 'Model & convergence', icon: BrainCircuit, group: 'ANALYSIS' },
  { id: 'logs', label: 'Worker logs', icon: TerminalSquare, group: 'SYSTEM' },
]

const COLORS = {
  blue: '#2878d0',
  green: '#21865d',
  amber: '#b98220',
  red: '#c44d4d',
  slate: '#8290a2',
  grid: '#edf1f6',
}

function titleCase(value?: string | null) {
  return String(value || 'not started').replaceAll('_', ' ').replaceAll('-', ' ').toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function statusClass(value?: string | null) {
  return String(value || 'unknown').trim().toLowerCase().replaceAll(' ', '-').replaceAll('_', '-')
}

function formatNumber(value: unknown, digits = 3) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '—'
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: digits }).format(number)
}

function formatPercent(value: unknown) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '—'
  return `${(number * 100).toFixed(1)}%`
}

function formatTime(value?: string) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

function candidateState(row: CandidateRow, config: DashboardPayload['config']) {
  const raw = String(row[config.experiment_status_column] ?? '').trim().toUpperCase()
  const measured = config.outcome_columns.every((column) => row[column] !== null && row[column] !== undefined && row[column] !== '')
  if (['', 'NOT_STARTED', 'NOT STARTED', 'PENDING', 'QUEUED', 'PLANNED'].includes(raw)) {
    return measured ? 'COMPLETED' : 'NOT_STARTED'
  }
  const aliases: Record<string, string> = {
    COMPLETE: 'COMPLETED', DONE: 'COMPLETED', FINISHED: 'COMPLETED', MEASURED: 'COMPLETED',
    IN_PROGRESS: 'RUNNING', 'IN PROGRESS': 'RUNNING', ERROR: 'FAILED', CANCELLED: 'SKIPPED', CANCELED: 'SKIPPED',
  }
  return aliases[raw] || raw
}

function StatusPill({ value }: { value?: string | null }) {
  const label = titleCase(value)
  return <span className={`pill ${statusClass(value)}`}>{label}</span>
}

function PageHeading({ title, description, aside }: { title: string; description: string; aside?: ReactNode }) {
  return (
    <div className="page-heading">
      <div>
        <h2>{title}</h2>
        <p>{description}</p>
      </div>
      {aside ? <div className="page-heading-aside">{aside}</div> : null}
    </div>
  )
}

function StatCard({ icon, label, value, hint, tone = 'blue' }: { icon: ReactNode; label: string; value: number | string; hint: string; tone?: 'blue' | 'green' | 'amber' | 'red' }) {
  return (
    <section className={`stat-card ${tone}`}>
      <div className="stat-icon">{icon}</div>
      <div className="stat-copy">
        <small>{label}</small>
        <strong>{typeof value === 'number' ? value.toLocaleString() : value}</strong>
        <em>{hint}</em>
      </div>
    </section>
  )
}

function Panel({ title, subtitle, action, children, className = '' }: { title: string; subtitle?: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${className}`}>
      <div className="panel-heading">
        <div>
          <h3>{title}</h3>
          {subtitle ? <p>{subtitle}</p> : null}
        </div>
        {action ? <div className="panel-action">{action}</div> : null}
      </div>
      {children}
    </section>
  )
}

function CampaignSourcePanel({ path, activePath, onPathChange, onBrowse, onApply, busy, browseBusy, workerAlive, workspace, experimentalDataPath, experimentIndexPath, campaign, campaignError }: {
  path: string
  activePath: string
  onPathChange: (value: string) => void
  onBrowse: () => void
  onApply: () => void
  busy: boolean
  browseBusy: boolean
  workerAlive: boolean
  workspace: string
  experimentalDataPath: string
  experimentIndexPath: string
  campaign: DashboardPayload['campaign']
  campaignError: string
}) {
  return (
    <Panel title="Campaign source" subtitle="Select the campaign data directory, not an individual CSV file." className="file-panel">
      <div style={{ display: 'flex', gap: 9, flexWrap: 'wrap', margin: '4px 0 10px' }}>
        <input
          value={path}
          onChange={(event) => onPathChange(event.target.value)}
          placeholder="C:\\SDL\\data\\<campaign-run>"
          aria-label="Campaign directory path"
          spellCheck={false}
          disabled={workerAlive || busy || browseBusy}
          style={{ flex: '1 1 420px', minWidth: 220, height: 37, border: '1px solid #dce3ec', borderRadius: 7, background: workerAlive ? '#f7f9fb' : '#fff', color: '#34445a', padding: '8px 11px', font: "11px 'DM Sans', sans-serif" }}
        />
        <button className="action" onClick={onBrowse} disabled={workerAlive || busy || browseBusy}>
          <FolderOpen size={14} /> {browseBusy ? 'Opening…' : 'Browse'}
        </button>
        <button className="action primary" onClick={onApply} disabled={workerAlive || busy || browseBusy || !path.trim()}>
          {busy ? 'Checking campaign…' : 'Use campaign'}
        </button>
      </div>
      <div className="file-rule"><Database size={14} /> Brain reads the campaign files and never modifies them. All Brain outputs are stored separately. Stop the worker before switching campaigns.</div>
      <div style={{ display: 'grid', gap: 4, marginTop: 10, color: '#8995a5', fontSize: 10, overflowWrap: 'anywhere' }}>
        <span><b style={{ color: '#596a80' }}>Active campaign:</b> {activePath || 'No campaign selected'}</span>
        <span><b style={{ color: '#596a80' }}>Experimental data:</b> {activePath ? experimentalDataPath : '—'}</span>
        <span><b style={{ color: '#596a80' }}>Experiment index:</b> {activePath ? experimentIndexPath : '—'}</span>
        <span><b style={{ color: '#596a80' }}>Campaign ID:</b> {campaign.campaign_id || '—'} <span>·</span> <b style={{ color: '#596a80' }}>Candidates:</b> {campaign.total_candidates || 0} <span>·</span> <b style={{ color: '#596a80' }}>Selected indices:</b> {campaign.selected_indices?.length || 0} <span>·</span> <b style={{ color: '#596a80' }}>Converged:</b> {campaign.converged ? 'Yes' : 'No'}</span>
        <span><b style={{ color: '#596a80' }}>Brain output workspace:</b> {workspace}</span>
      </div>
      {campaignError ? <div className="alert alert-error" style={{ marginTop: 9 }}><AlertCircle size={15} /><span>{campaignError}</span></div> : null}
    </Panel>
  )
}

function EmptyState({ icon, title, description }: { icon: ReactNode; title: string; description: string }) {
  return (
    <div className="empty-state">
      <div className="empty-icon">{icon}</div>
      <b>{title}</b>
      <span>{description}</span>
    </div>
  )
}

function Pagination({ page, limit, total, onChange }: { page: number; limit: number; total: number; onChange: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / limit))
  return (
    <div className="pagination">
      <span>Showing {total === 0 ? 0 : (page - 1) * limit + 1}–{Math.min(page * limit, total)} of {total.toLocaleString()}</span>
      <div>
        <button className="action" disabled={page <= 1} onClick={() => onChange(page - 1)}><ChevronLeft size={14} /> Previous</button>
        <span className="page-count">Page {page} of {pages}</span>
        <button className="action" disabled={page >= pages} onClick={() => onChange(page + 1)}>Next <ChevronRight size={14} /></button>
      </div>
    </div>
  )
}

function UncertaintyChart({ history }: { history: HistoryPoint[] }) {
  const data = history.map((point) => ({
    ...point,
    iteration_label: `#${point.iteration}`,
  }))
  if (!data.length) {
    return <EmptyState icon={<TrendingDown size={20} />} title="No model history yet" description="The uncertainty plot appears after the first GP model fit." />
  }
  return (
    <div className="chart-wrap">
      <ResponsiveContainer width="100%" height={270}>
        <LineChart data={data} margin={{ top: 8, right: 15, left: 0, bottom: 4 }}>
          <CartesianGrid stroke={COLORS.grid} strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="iteration_label" tick={{ fill: '#8391a3', fontSize: 10 }} axisLine={false} tickLine={false} />
          <YAxis tick={{ fill: '#8391a3', fontSize: 10 }} axisLine={false} tickLine={false} width={45} />
          <Tooltip contentStyle={{ border: '1px solid #e4eaf1', borderRadius: 9, fontSize: 11 }} formatter={(value: unknown) => [formatNumber(value, 4), 'Mean posterior SD']} />
          <Line type="monotone" dataKey="global_mean_posterior_sd_standardized" name="Global mean posterior SD" stroke={COLORS.blue} strokeWidth={2.5} dot={{ r: 3, fill: COLORS.blue, strokeWidth: 0 }} activeDot={{ r: 5 }} />
        </LineChart>
      </ResponsiveContainer>
      <div className="chart-footnote">Lower values indicate lower average posterior uncertainty across the candidate pool.</div>
    </div>
  )
}

function AcquisitionChart({ recommendations, idColumn }: { recommendations: RecommendationRow[]; idColumn: string }) {
  const data = [...recommendations]
    .filter((row) => Number.isFinite(Number(row.combined_acquisition_score)))
    .sort((a, b) => Number(a.iteration || 0) - Number(b.iteration || 0) || Number(a.batch_order || 0) - Number(b.batch_order || 0))
    .slice(-10)
    .map((row) => ({
      candidate: String(row[idColumn] ?? row.candidate_id ?? row.id ?? 'Candidate'),
      score: Number(row.combined_acquisition_score),
      order: Number(row.batch_order || 0),
    }))
  if (!data.length) {
    return <EmptyState icon={<Target size={20} />} title="No recommendations yet" description="Start the worker after the minimum measurements are available." />
  }
  return (
    <div className="chart-wrap">
      <ResponsiveContainer width="100%" height={230}>
        <BarChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 28 }}>
          <CartesianGrid stroke={COLORS.grid} strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="candidate" angle={-18} textAnchor="end" interval={0} tick={{ fill: '#8391a3', fontSize: 9 }} axisLine={false} tickLine={false} />
          <YAxis tick={{ fill: '#8391a3', fontSize: 10 }} axisLine={false} tickLine={false} width={48} />
          <Tooltip contentStyle={{ border: '1px solid #e4eaf1', borderRadius: 9, fontSize: 11 }} formatter={(value: unknown) => [formatNumber(value, 6), 'Combined score']} />
          <Bar dataKey="score" radius={[4, 4, 0, 0]} maxBarSize={32}>
            {data.map((entry) => <Cell key={entry.candidate} fill={entry.order === 1 ? COLORS.green : COLORS.blue} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <div className="chart-footnote">Recent recommendations, ordered within their generated batch.</div>
    </div>
  )
}

function CandidateSpaceChart({ candidates, config }: { candidates: CandidateRow[]; config: DashboardPayload['config'] }) {
  const [xKey, yKey] = config.parameter_columns
  if (!xKey || !yKey) {
    return <EmptyState icon={<CircleDot size={20} />} title="Two parameters are needed" description="The design-space plot uses the first two configured input parameters." />
  }
  const grouped = ['COMPLETED', 'RUNNING', 'NOT_STARTED', 'FAILED', 'SKIPPED'].map((state) => ({
    state,
    data: candidates.filter((row) => candidateState(row, config) === state && Number.isFinite(Number(row[xKey])) && Number.isFinite(Number(row[yKey]))).map((row) => ({
      x: Number(row[xKey]),
      y: Number(row[yKey]),
      candidate: String(row[config.candidate_id_column] ?? ''),
    })),
  }))
  const fill: Record<string, string> = { COMPLETED: COLORS.green, RUNNING: COLORS.amber, NOT_STARTED: COLORS.blue, FAILED: COLORS.red, SKIPPED: '#9ca8b7' }
  const hasPoints = grouped.some((group) => group.data.length > 0)
  if (!hasPoints) return <EmptyState icon={<CircleDot size={20} />} title="No candidate coordinates" description="The configured parameter columns do not contain plottable numeric values." />
  return (
    <div className="chart-wrap">
      <ResponsiveContainer width="100%" height={295}>
        <ScatterChart margin={{ top: 8, right: 18, left: 2, bottom: 8 }}>
          <CartesianGrid stroke={COLORS.grid} strokeDasharray="3 3" />
          <XAxis type="number" dataKey="x" name={xKey} tick={{ fill: '#8391a3', fontSize: 10 }} axisLine={false} tickLine={false} label={{ value: xKey, position: 'insideBottom', offset: -2, fontSize: 10, fill: '#718096' }} />
          <YAxis type="number" dataKey="y" name={yKey} tick={{ fill: '#8391a3', fontSize: 10 }} axisLine={false} tickLine={false} width={55} label={{ value: yKey, angle: -90, position: 'insideLeft', fontSize: 10, fill: '#718096' }} />
          <ZAxis range={[35, 35]} />
          <Tooltip cursor={{ strokeDasharray: '3 3' }} contentStyle={{ border: '1px solid #e4eaf1', borderRadius: 9, fontSize: 11 }} formatter={(value: unknown) => formatNumber(value, 4)} labelFormatter={(_, payload) => payload?.[0]?.payload?.candidate || ''} />
          <Legend wrapperStyle={{ fontSize: 10, color: '#718096' }} />
          {grouped.filter((group) => group.data.length > 0).map((group) => <Scatter key={group.state} name={titleCase(group.state)} data={group.data} fill={fill[group.state]} fillOpacity={0.72} />)}
        </ScatterChart>
      </ResponsiveContainer>
      <div className="chart-footnote">Candidate-space coverage by experiment status. The worker does not change these parameter values.</div>
    </div>
  )
}

function MetricScatterChart({ candidates, config, metric }: { candidates: CandidateRow[]; config: DashboardPayload['config']; metric: string }) {
  const parameter = config.parameter_columns[0]
  const data = candidates.filter((row) => candidateState(row, config) === 'COMPLETED' && row[metric] !== null && row[metric] !== undefined && row[metric] !== '' && Number.isFinite(Number(row[parameter])) && Number.isFinite(Number(row[metric]))).map((row) => ({
    parameter: Number(row[parameter]),
    measured: Number(row[metric]),
    candidate: String(row[config.candidate_id_column] ?? ''),
  }))
  if (!parameter || !data.length) return <EmptyState icon={<Activity size={20} />} title="No measured points for this outcome" description="Completed measurement values will appear here." />
  return (
    <div className="chart-wrap">
      <ResponsiveContainer width="100%" height={280}>
        <ScatterChart margin={{ top: 8, right: 18, left: 2, bottom: 8 }}>
          <CartesianGrid stroke={COLORS.grid} strokeDasharray="3 3" />
          <XAxis type="number" dataKey="parameter" name={parameter} tick={{ fill: '#8391a3', fontSize: 10 }} axisLine={false} tickLine={false} />
          <YAxis type="number" dataKey="measured" name={metric} tick={{ fill: '#8391a3', fontSize: 10 }} axisLine={false} tickLine={false} width={58} />
          <Tooltip contentStyle={{ border: '1px solid #e4eaf1', borderRadius: 9, fontSize: 11 }} formatter={(value: unknown) => formatNumber(value, 5)} labelFormatter={(_, payload) => payload?.[0]?.payload?.candidate || ''} />
          <Scatter name={metric} data={data} fill={COLORS.blue} fillOpacity={0.75} />
        </ScatterChart>
      </ResponsiveContainer>
      <div className="chart-footnote">Measured {metric} against {parameter}; no unmeasured GP predictions are fabricated for this plot.</div>
    </div>
  )
}

function App() {
  const [section, setSection] = useState<Section>('overview')
  const [data, setData] = useState<DashboardPayload | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [busyCommand, setBusyCommand] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [candidatePage, setCandidatePage] = useState(1)
  const [candidateFilter, setCandidateFilter] = useState('ALL')
  const [candidateResult, setCandidateResult] = useState<PageResult<CandidateRow> | null>(null)
  const [recommendationPage, setRecommendationPage] = useState(1)
  const [recommendationResult, setRecommendationResult] = useState<PageResult<RecommendationRow> | null>(null)
  const [metric, setMetric] = useState('')
  const [logs, setLogs] = useState<string[]>([])
  const [campaignPath, setCampaignPath] = useState('')

  const refresh = useCallback(async (quiet = false) => {
    if (quiet) setRefreshing(true)
    try {
      const payload = await api.dashboard()
      setData(payload)
      setCampaignPath((current) => current || payload.campaign_path || '')
      setError('')
      setMetric((current) => current || payload.config.outcome_columns[0] || '')
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load dashboard data.')
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => void refresh(true), 5000)
    return () => window.clearInterval(timer)
  }, [refresh])

  const loadCandidatePage = useCallback(async () => {
    if (section !== 'candidates') return
    try {
      const result = await api.candidates((candidatePage - 1) * 25, 25, candidateFilter)
      setCandidateResult(result)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load candidates.')
    }
  }, [candidateFilter, candidatePage, section, data?.last_updated])

  useEffect(() => { void loadCandidatePage() }, [loadCandidatePage])

  const loadRecommendationPage = useCallback(async () => {
    if (section !== 'recommendations') return
    try {
      const result = await api.recommendations((recommendationPage - 1) * 25, 25)
      setRecommendationResult(result)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load recommendations.')
    }
  }, [recommendationPage, section, data?.last_updated])

  useEffect(() => { void loadRecommendationPage() }, [loadRecommendationPage])

  const loadLogs = useCallback(async () => {
    if (section !== 'logs') return
    try {
      const result = await api.logs('worker', 300)
      setLogs(result.lines)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not load worker logs.')
    }
  }, [section])

  useEffect(() => { void loadLogs() }, [loadLogs, data?.status.last_updated])

  const handleControl = async (command: 'START' | 'PAUSE' | 'RESUME' | 'STOP') => {
    setBusyCommand(command)
    setNotice('')
    try {
      const result = await api.control(command)
      setNotice(result.message)
      await refresh(true)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : `Could not ${command.toLowerCase()} the worker.`)
    } finally {
      setBusyCommand('')
    }
  }

  const handleBrowseCampaign = async () => {
    setBusyCommand('BROWSE')
    setNotice('')
    setError('')
    try {
      const result = await api.browseCampaignFolder(campaignPath.trim())
      if (!result.cancelled && result.path) setCampaignPath(result.path)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not open the campaign folder picker.')
    } finally {
      setBusyCommand('')
    }
  }

  const handleSetCampaignPath = async () => {
    setBusyCommand('SOURCE')
    setNotice('')
    setError('')
    try {
      const result = await api.setCampaignPath(campaignPath.trim())
      setNotice(result.message)
      setCandidatePage(1)
      setCandidateFilter('ALL')
      await refresh(true)
      if (section === 'candidates') {
        const page = await api.candidates(0, 25, 'ALL')
        setCandidateResult(page)
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not set the campaign directory.')
    } finally {
      setBusyCommand('')
    }
  }

  useEffect(() => {
    if (data?.campaign_path) setCampaignPath(data.campaign_path)
  }, [data?.campaign_path])

  const currentSection = NAV_ITEMS.find((item) => item.id === section)
  const history = data?.history || data?.status.history || []
  const candidateRows = candidateResult?.rows || []
  const recommendationRows = recommendationResult?.rows || []
  const latestHistory = history.length ? history[history.length - 1] : undefined
  const modelOutcomes = data?.status.model?.outcomes || {}
  const selectedMetric = metric || data?.config.outcome_columns[0] || ''

  const storedWorkerState = String(data?.status.state || 'NOT STARTED').toUpperCase()
  const workerState = data?.worker_alive ? (data.status.state || 'RUNNING') : (['RUNNING', 'STARTING'].includes(storedWorkerState) ? 'WORKER NOT DETECTED' : (data?.status.state || 'NOT STARTED'))
  const workerPhase = titleCase(data?.status.phase || 'idle')

  const metricObservationRows = useMemo(() => {
    if (!data) return []
    return data.config.outcome_columns.map((name) => ({
      name,
      observations: modelOutcomes[name]?.observations ?? data.status.model?.observations?.[name] ?? 0,
      meanSd: modelOutcomes[name]?.mean_posterior_sd_standardized,
      reduction: modelOutcomes[name]?.uncertainty_reduction_fraction,
    }))
  }, [data, modelOutcomes])

  if (loading && !data) {
    return <div className="boot-screen"><div className="boot-mark"><Activity size={24} /></div><div className="boot-spinner"><LoaderCircle size={18} /></div><b>Loading Active Learning Workbench</b><span>Connecting to the local workspace…</span></div>
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><BrainCircuit size={21} /></div>
          <div><b>SDL RESEARCH</b><small>Active Learning</small></div>
        </div>
        <div className="sidebar-label">NAVIGATION</div>
        {['WORKSPACE', 'ANALYSIS', 'SYSTEM'].map((group) => (
          <div className="nav-group" key={group}>
            <div className="nav-group-label">{group}</div>
            <nav>
              {NAV_ITEMS.filter((item) => item.group === group).map((item) => {
                const Icon = item.icon
                return <button key={item.id} className={`nav-link ${section === item.id ? 'active' : ''}`} onClick={() => setSection(item.id)}><Icon size={17} /><span>{item.label}</span>{section === item.id ? <span className="nav-active-mark" /> : null}</button>
              })}
            </nav>
          </div>
        ))}
        <div className="sidebar-bottom">
          <div className="sidebar-engine-icon"><Server size={16} /></div>
          <div className="sidebar-engine-copy"><b>Local engine</b><small>{data?.worker_alive ? 'Worker connected' : 'Worker not running'}</small></div>
          <span className={`online-dot ${data?.worker_alive ? 'on' : ''}`} />
        </div>
        <div className="sidebar-version">STANDALONE WORKSPACE · V1.0</div>
      </aside>

      <main className="main-shell">
        <header className="topbar">
          <div className="topbar-title">
            <div className="breadcrumb"><span>RESEARCH AUTOMATION</span><span className="crumb-divider">/</span><b>ACTIVE LEARNING</b></div>
            <h1>{currentSection?.label || 'Active Learning'}</h1>
          </div>
          <div className="topbar-right">
            <div className="connection-state"><span className={`online-dot ${data?.worker_alive ? 'on' : ''}`} /><span>{data?.worker_alive ? 'WORKER ONLINE' : 'WORKER IDLE'}</span></div>
            <div className="topbar-divider" />
            <button className="icon-button" title="Refresh dashboard" onClick={() => void refresh(true)} disabled={refreshing}><RefreshCw size={16} className={refreshing ? 'spin' : ''} /></button>
            <div className="avatar">AL</div>
          </div>
        </header>

        <div className="content-area">
          {error ? <div className="alert alert-error"><AlertCircle size={17} /><span>{error}</span><button onClick={() => setError('')} aria-label="Dismiss error"><XCircle size={16} /></button></div> : null}
          {notice ? <div className="alert alert-success"><CheckCircle2 size={17} /><span>{notice}</span><button onClick={() => setNotice('')} aria-label="Dismiss notice"><XCircle size={16} /></button></div> : null}

          {section === 'overview' && data ? <>
            <PageHeading title="Active learning overview" description="Global uncertainty exploration across the campaign candidate design space." aside={<div className="updated-label"><Clock3 size={13} /> Updated {formatTime(data.status.last_updated || data.last_updated)}</div>} />
            <CampaignSourcePanel path={campaignPath} activePath={data.campaign_path} onPathChange={setCampaignPath} onBrowse={() => void handleBrowseCampaign()} onApply={() => void handleSetCampaignPath()} busy={busyCommand === 'SOURCE'} browseBusy={busyCommand === 'BROWSE'} workerAlive={data.worker_alive} workspace={data.workspace} experimentalDataPath={data.experimental_data_path} experimentIndexPath={data.experiment_index_path} campaign={data.campaign} campaignError={data.campaign_error} />
            <div className="stats-grid">
              <StatCard icon={<FlaskConical />} label="Candidate experiments" value={data.counts.total} hint="Total design space" />
              <StatCard icon={<CheckCircle2 />} label="Measured candidates" value={data.counts.completed} hint={`${data.counts.total ? formatPercent(data.counts.completed / data.counts.total) : '0%'} of candidate pool`} tone="green" />
              <StatCard icon={<Clock3 />} label="Awaiting measurement" value={data.status.counts?.awaiting_results ?? 0} hint="Current recommendation batch" tone="amber" />
              <StatCard icon={<Target />} label="Available candidates" value={data.status.counts?.available_not_recommended ?? data.counts.not_started} hint="Not yet recommended" />
            </div>

            <section className="worker-control panel">
              <div className="worker-control-main">
                <div className={`worker-symbol ${data.worker_alive ? 'running' : ''}`}><Zap size={18} /></div>
                <div>
                  <div className="worker-heading"><h3>Active-learning worker</h3><StatusPill value={workerState} /></div>
                  <p>{data.status.message || 'Worker is ready. Start the engine to fit the Gaussian Processes and propose the next batch.'}</p>
                  <small>Phase: {workerPhase} <span>·</span> Iteration: {data.status.iteration ?? 0} <span>·</span> Poll interval: {data.config.poll_interval_seconds}s</small>
                </div>
              </div>
              <div className="worker-controls">
                <button className="action primary" disabled={!!busyCommand || data.worker_alive || !data.campaign_valid} onClick={() => void handleControl('START')}><Play size={13} /> {busyCommand === 'START' ? 'Starting…' : 'Start worker'}</button>
                <button className="action" disabled={!!busyCommand || !data.worker_alive || String(data.status.state).toUpperCase() === 'PAUSED'} onClick={() => void handleControl('PAUSE')}><Pause size={13} /> Pause</button>
                <button className="action" disabled={!!busyCommand || (!data.worker_alive && !['PAUSED', 'STOPPED'].includes(String(data.status.state).toUpperCase()))} onClick={() => void handleControl('RESUME')}><Play size={13} /> Resume</button>
                <button className="action danger" disabled={!!busyCommand || !data.worker_alive} onClick={() => void handleControl('STOP')}><Square size={12} /> Stop</button>
              </div>
            </section>

            {data.status.last_error ? <div className="alert alert-error model-error"><AlertCircle size={17} /><span>{data.status.last_error}</span></div> : null}

            <div className="dashboard-grid">
              <Panel title="Global posterior uncertainty" subtitle="Mean standardized posterior SD across the complete candidate pool." action={<span className="panel-mini-label">ITERATION HISTORY</span>}>
                <UncertaintyChart history={history} />
                <div className="inline-metrics">
                  <div><small>Current global SD</small><b>{formatNumber(latestHistory?.global_mean_posterior_sd_standardized, 4)}</b></div>
                  <div><small>Global uncertainty reduction</small><b>{formatPercent(data.status.convergence?.global_uncertainty_reduction_fraction ?? latestHistory?.global_uncertainty_reduction_fraction)}</b></div>
                  <div><small>Convergence review</small><b>{titleCase(data.status.convergence?.status || 'not evaluated')}</b></div>
                </div>
              </Panel>
              <Panel title="Latest acquisition batch" subtitle="Candidates ranked by combined global uncertainty reduction." action={<button className="text-action" onClick={() => setSection('recommendations')}>View all →</button>}>
                <AcquisitionChart recommendations={data.recommendations} idColumn={data.config.candidate_id_column} />
                <div className="batch-summary-row"><span>Batch size configured</span><b>{data.config.batch_size}</b></div>
                <div className="batch-summary-row"><span>Ax completed trials</span><b>{data.status.ax_completed_trials ?? data.counts.completed}</b></div>
              </Panel>
            </div>

            <div className="bottom-grid">
              <Panel title="Design-space coverage" subtitle="Candidate positions grouped by experiment status." action={<button className="text-action" onClick={() => setSection('candidates')}>Candidate pool →</button>}>
                <CandidateSpaceChart candidates={data.candidate_rows} config={data.config} />
              </Panel>
              <Panel title="Outcome model status" subtitle="Independent exact Gaussian Process per measured property." action={<button className="text-action" onClick={() => setSection('model')}>Model details →</button>}>
                <div className="outcome-list">
                  {data.config.outcome_columns.map((name) => {
                    const outcome = modelOutcomes[name]
                    const observed = outcome?.observations ?? data.status.model?.observations?.[name] ?? 0
                    return <div className="outcome-row" key={name}>
                      <div className="outcome-title"><span className="outcome-dot" /><b>{name}</b><small>{observed} observations</small></div>
                      <div className="outcome-values"><span>Mean SD <b>{formatNumber(outcome?.mean_posterior_sd_standardized, 4)}</b></span><span>Reduction <b>{formatPercent(outcome?.uncertainty_reduction_fraction)}</b></span></div>
                    </div>
                  })}
                  {!data.config.outcome_columns.length ? <EmptyState icon={<Activity size={18} />} title="No outcome columns configured" description="Add outcome columns in config.yaml." /> : null}
                </div>
                <div className={`convergence-note ${data.status.convergence?.plateau_candidate ? 'plateau' : ''}`}>
                  <div>{data.status.convergence?.plateau_candidate ? <AlertCircle size={15} /> : <TrendingDown size={15} />}</div>
                  <span>{data.status.convergence?.interpretation || 'Convergence is evaluated after enough model updates have been recorded.'}</span>
                </div>
              </Panel>
            </div>
          </> : null}

          {section === 'candidates' && data ? <>
            <PageHeading title="Candidate pool" description="All candidate experiments from the selected campaign. Brain reads the campaign files without modifying them." aside={<StatusPill value={data.campaign_valid ? 'Campaign ready' : 'Campaign not selected'} />} />
            <CampaignSourcePanel path={campaignPath} activePath={data.campaign_path} onPathChange={setCampaignPath} onBrowse={() => void handleBrowseCampaign()} onApply={() => void handleSetCampaignPath()} busy={busyCommand === 'SOURCE'} browseBusy={busyCommand === 'BROWSE'} workerAlive={data.worker_alive} workspace={data.workspace} experimentalDataPath={data.experimental_data_path} experimentIndexPath={data.experiment_index_path} campaign={data.campaign} campaignError={data.campaign_error} />
            <Panel title="Candidate pool summary" subtitle="Live counts from experimental_data.csv in the selected campaign directory." className="file-panel">
              <div className="file-tools">
                <a className="action" href="/api/download/candidates"><ArrowDownToLine size={14} /> Download current CSV</a>
              </div>
              <div className="file-stats"><span><b>{data.counts.total.toLocaleString()}</b> candidates</span><span><b>{data.counts.completed.toLocaleString()}</b> completed</span><span><b>{data.counts.running.toLocaleString()}</b> running</span><span><b>{data.counts.not_started.toLocaleString()}</b> not started</span><span><b>{data.counts.failed.toLocaleString()}</b> failed</span></div>
            </Panel>
            <Panel title="Candidate records" subtitle="Use the status filter to inspect specific experiment states." action={<select className="select-control" value={candidateFilter} onChange={(event) => { setCandidateFilter(event.target.value); setCandidatePage(1) }}><option value="ALL">All states</option><option value="COMPLETED">Completed</option><option value="RUNNING">Running</option><option value="NOT_STARTED">Not started</option><option value="FAILED">Failed</option><option value="SKIPPED">Skipped</option></select>}>
              <div className="table-scroll"><table><thead><tr><th>Candidate index</th><th>Experiment ID</th><th>Experiment name</th>{data.config.parameter_columns.map((name) => <th key={name}>{name}</th>)}{data.config.outcome_columns.map((name) => <th key={name}>{name}</th>)}<th>Status</th></tr></thead><tbody>
                {candidateRows.map((row) => <tr key={String(row[data.config.candidate_id_column])}><td><b className="mono">{String(row[data.config.candidate_id_column] ?? '—')}</b></td><td><b className="mono">{String(row.experiment_id ?? '—')}</b></td><td>{String(row.experiment_name ?? '—')}</td>{data.config.parameter_columns.map((name) => <td key={name}>{formatNumber(row[name], 5)}</td>)}{data.config.outcome_columns.map((name) => <td key={name}>{formatNumber(row[name], 5)}</td>)}<td><StatusPill value={candidateState(row, data.config)} /></td></tr>)}
                {!candidateRows.length ? <tr><td colSpan={data.config.parameter_columns.length + data.config.outcome_columns.length + 4}><EmptyState icon={<Database size={19} />} title="No candidate records" description="Select a campaign directory containing experiment_index.yaml and experimental_data.csv to get started." /></td></tr> : null}
              </tbody></table></div>
              {candidateResult ? <Pagination page={candidatePage} limit={candidateResult.limit} total={candidateResult.total} onChange={setCandidatePage} /> : null}
            </Panel>
          </> : null}

          {section === 'recommendations' && data ? <>
            <PageHeading title="Recommendations" description="Rolling candidate batches proposed by qNegIntegratedPosteriorVariance." aside={<StatusPill value={data.recommendations_exists ? 'History available' : 'No recommendations'} />} />
            <div className="stats-grid compact-stats">
              <StatCard icon={<Target />} label="Total recommendations" value={data.recommendation_total} hint="Append-only recommendation history" />
              <StatCard icon={<Clock3 />} label="Awaiting results" value={data.status.counts?.awaiting_results ?? 0} hint="Recommended or running" tone="amber" />
              <StatCard icon={<CheckCircle2 />} label="Completed" value={data.counts.completed} hint="Measured candidate rows" tone="green" />
              <StatCard icon={<Gauge />} label="Batch size" value={data.config.batch_size} hint="Candidates per iteration" />
            </div>
            <Panel title="Acquisition scores" subtitle="Combined score for the latest proposed candidates; higher qNIPV score is preferred by the selection routine.">
              <AcquisitionChart recommendations={data.recommendations} idColumn={data.config.candidate_id_column} />
            </Panel>
            <Panel title="Recommendation history" subtitle="Most recent recommendations first." action={<a className="action" href="/api/download/recommendations"><ArrowDownToLine size={14} /> Download CSV</a>}>
              <div className="table-scroll"><table><thead><tr><th>Candidate ID</th><th>Iteration</th><th>Batch order</th>{data.config.parameter_columns.map((name) => <th key={name}>{name}</th>)}<th>Combined score</th><th>Status</th><th>Recommended at</th></tr></thead><tbody>
                {recommendationRows.map((row, index) => <tr key={`${String(row.candidate_id ?? index)}-${String(row.iteration ?? 0)}`}><td><b className="mono">{String(row[data.config.candidate_id_column] ?? row.candidate_id ?? '—')}</b></td><td>{row.iteration ?? '—'}</td><td>{row.batch_order ?? '—'}</td>{data.config.parameter_columns.map((name) => <td key={name}>{formatNumber(row[name], 5)}</td>)}<td>{formatNumber(row.combined_acquisition_score, 7)}</td><td><StatusPill value={String(row.recommendation_status ?? 'RECOMMENDED')} /></td><td>{formatTime(String(row.recommended_at ?? ''))}</td></tr>)}
                {!recommendationRows.length ? <tr><td colSpan={data.config.parameter_columns.length + 7}><EmptyState icon={<Target size={19} />} title="No recommendations generated" description="The worker waits for sufficient measured observations before proposing the first batch." /></td></tr> : null}
              </tbody></table></div>
              {recommendationResult ? <Pagination page={recommendationPage} limit={recommendationResult.limit} total={recommendationResult.total} onChange={setRecommendationPage} /> : null}
            </Panel>
          </> : null}

          {section === 'model' && data ? <>
            <PageHeading title="Model & convergence" description="Monitor GP observation coverage, posterior uncertainty, and progress toward a global uncertainty plateau." aside={<StatusPill value={data.status.convergence?.status || 'Exploring'} />} />
            <div className="model-summary-grid">
              <div className="model-summary-card"><div className="summary-icon"><BrainCircuit size={17} /></div><small>Model family</small><b>{data.status.model?.type || 'Independent exact Gaussian Processes'}</b><span>One model for each outcome</span></div>
              <div className="model-summary-card"><div className="summary-icon"><Target size={17} /></div><small>Acquisition function</small><b>qNegIntegratedPosteriorVariance</b><span>Global posterior variance reduction</span></div>
              <div className="model-summary-card"><div className="summary-icon"><FlaskConical size={17} /></div><small>Training observations</small><b>{data.counts.completed}</b><span>Completed candidate experiments</span></div>
              <div className="model-summary-card"><div className="summary-icon"><Workflow size={17} /></div><small>Active dimensions</small><b>{data.status.model?.active_parameters?.length ?? data.config.parameter_columns.length}</b><span>{data.config.parameter_columns.length} configured parameters</span></div>
            </div>
            <div className="dashboard-grid model-grid">
              <Panel title="Global uncertainty trend" subtitle="Mean standardized posterior standard deviation over the complete candidate pool.">
                <UncertaintyChart history={history} />
              </Panel>
              <Panel title="Convergence assessment" subtitle="Advisory diagnostic; the worker does not stop automatically at a plateau candidate.">
                <div className={`convergence-card ${data.status.convergence?.plateau_candidate ? 'plateau' : ''}`}>
                  <div className="convergence-emblem">{data.status.convergence?.plateau_candidate ? <AlertCircle size={21} /> : <TrendingDown size={21} />}</div>
                  <div><small>Current assessment</small><h3>{titleCase(data.status.convergence?.status || 'Exploring')}</h3></div>
                  <div className="convergence-number">{formatPercent(data.status.convergence?.global_uncertainty_reduction_fraction)}<small>uncertainty reduction</small></div>
                  <p>{data.status.convergence?.interpretation || 'A convergence review will be available after several model updates.'}</p>
                  <div className="advisory-note">Review measured data quality and scientific coverage before deciding when to stop the campaign.</div>
                </div>
              </Panel>
            </div>
            <Panel title="Per-outcome model diagnostics" subtitle="Standardized uncertainty allows outcomes measured in different physical units to be compared fairly." action={<select className="select-control" value={selectedMetric} onChange={(event) => setMetric(event.target.value)}>{data.config.outcome_columns.map((name) => <option value={name} key={name}>{name}</option>)}</select>}>
              <div className="diagnostic-layout">
                <div className="diagnostic-table">
                  <div className="diagnostic-row diagnostic-header"><span>Outcome</span><span>Observations</span><span>Mean posterior SD</span><span>Uncertainty reduction</span></div>
                  {metricObservationRows.map((row) => <button key={row.name} className={`diagnostic-row ${selectedMetric === row.name ? 'selected' : ''}`} onClick={() => setMetric(row.name)}><b>{row.name}</b><span>{row.observations}</span><span>{formatNumber(row.meanSd, 4)}</span><span>{formatPercent(row.reduction)}</span></button>)}
                  {!metricObservationRows.length ? <EmptyState icon={<BrainCircuit size={18} />} title="No outcome models configured" description="Add outcome columns to config.yaml." /> : null}
                </div>
                <div className="diagnostic-plot">
                  <div className="diagnostic-plot-heading"><b>Measured data distribution</b><small>{selectedMetric} vs {data.config.parameter_columns[0]}</small></div>
                  <MetricScatterChart candidates={data.candidate_rows} config={data.config} metric={selectedMetric} />
                </div>
              </div>
            </Panel>
            <Panel title="Candidate design-space coverage" subtitle="Status across the first two configured parameter dimensions.">
              <CandidateSpaceChart candidates={data.candidate_rows} config={data.config} />
              {data.candidate_rows_truncated ? <div className="chart-footnote">The design-space plot is sampled from the first 1,000 rows for responsiveness.</div> : null}
            </Panel>
          </> : null}

          {section === 'logs' && data ? <>
            <PageHeading title="Worker logs" description="Runtime messages written by the independent Ax/BoTorch worker." aside={<button className="action" onClick={() => void loadLogs()}><RefreshCw size={13} /> Refresh log</button>} />
            <Panel title="active_learning.log" subtitle={`${logs.length} most recent log lines`} className="log-panel">
              {logs.length ? <pre className="log-output">{logs.join('\n')}</pre> : <EmptyState icon={<TerminalSquare size={20} />} title="No log output yet" description="Start the worker to see its setup, model-fitting, and recommendation messages." />}
            </Panel>
            <Panel title="Workspace files" subtitle="The same file-based handoff is retained; the React interface does not replace the CSV/YAML workflow.">
              <div className="workspace-files">
                <div><Database size={16} /><b>experimental_data.csv</b><span>Campaign candidate IDs, experiment names, data paths, input parameters and measured outcomes. Read only.</span></div>
                <div><Workflow size={16} /><b>experiment_index.yaml</b><span>Campaign ID, candidate-index mapping, selected indices and convergence flag. Read only for now.</span></div>
                <div><Target size={16} /><b>recommendations.csv</b><span>Brain-owned recommendation history and acquisition scores.</span></div>
                <div><Activity size={16} /><b>status.yaml</b><span>Brain worker state, model diagnostics, uncertainty history and convergence status.</span></div>
                <div><Workflow size={16} /><b>control.yaml</b><span>Brain-local START, PAUSE, RESUME and STOP commands.</span></div>
              </div>
            </Panel>
          </> : null}

          <footer className="app-footer">ACTIVE LEARNING WORKBENCH <span>·</span> Ax + BoTorch <span>·</span> Campaign folder input <span>·</span> Orchestration hand-off not connected</footer>
        </div>
      </main>
    </div>
  )
}

export default App
