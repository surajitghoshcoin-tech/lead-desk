import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowDown, ArrowUpRight, Bolt, ChevronRight, CircleHelp, Copy, Flame, FlaskConical,
  Gauge, KeyRound, LayoutGrid, Mail, MessageCircle, Search, Target, Upload, Users, X,
} from 'lucide-react'
import { samples, statuses, verticals } from './leads'
import type { Lead, Status, Vertical } from './leads'
import './style.css'

const serviceKeys = Object.keys(verticals) as Vertical[]
const apiBase = (import.meta.env.VITE_API_URL || '').trim().replace(/\/+$/, '')
const discoveryLocations = [
  'All India', 'Mumbai', 'Delhi', 'Bengaluru', 'Hyderabad', 'Chennai', 'Kolkata',
  'Pune', 'Ahmedabad', 'Jaipur', 'Lucknow', 'Surat', 'Kochi', 'Chandigarh', 'Indore', 'Bhubaneswar',
]
const modalTitles = {
  simulator: 'Test lead simulator',
  import: 'Import leads',
  discover: 'Find free leads',
  access: 'Dashboard access',
}
type ModalKind = keyof typeof modalTitles

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}

async function api<T>(path: string, token: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (token) headers.set('Authorization', 'Bearer ' + token)
  if (typeof init?.body === 'string') headers.set('Content-Type', 'application/json')
  const response = await fetch(apiBase + '/api' + path, { ...init, headers })
  const data = await response.json()
  if (!response.ok) {
    if (typeof data.detail === 'string') throw new Error(data.detail)
    const list = data.detail?.invalid_rows
    if (list) throw new Error(list.map((row: {row: number; error: string}) =>
      'Row ' + row.row + ' · ' + row.error).join(' | '))
    throw new Error('The request could not be completed. Check the submitted fields.')
  }
  return data
}

function Modal({ children, onClose, drawer = false, label }: {
  children: ReactNode; onClose: () => void; drawer?: boolean; label: string
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  return <dialog ref={ref} className={drawer ? 'drawer' : 'modal'} aria-label={label}
    onCancel={event => { event.preventDefault(); onClose() }}
    onClick={event => { if (event.target === event.currentTarget) onClose() }}>
    <div className="dialog-inner">
      <button className="icon-button dismiss" aria-label="Close" onClick={onClose}><X size={20}/></button>
      {children}
    </div>
  </dialog>
}

function LeadDrawer({ lead, token, smtp, onClose, onUpdate }: {
  lead: Lead; token: string; smtp: boolean; onClose: () => void; onUpdate: (lead: Lead) => void
}) {
  const [message, setMessage] = useState(lead.message)
  const [subject, setSubject] = useState(lead.subject)
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const protectedLead = lead.vertical === 'homecare' || lead.vertical === 'healthcare'
  const Service = verticals[lead.vertical].icon
  const whatsapp = lead.whatsapp_url && message.trim()
    ? lead.whatsapp_url.split('?')[0] + '?text=' + encodeURIComponent(message) : null

  async function update(path: string, method: string, body: object) {
    setBusy(true)
    setNotice('')
    try {
      onUpdate(await api<Lead>('/leads/' + lead.id + path, token, {
        method, body: JSON.stringify(body),
      }))
      setNotice(path === '/send-email' ? 'Email sent.' : 'Status saved.')
    } catch (error) {
      setNotice(errorText(error))
      if (path === '/send-email') {
        try {
          const refreshed = await api<{leads: Lead[]}>('/leads', token)
          const match = refreshed.leads.find(item => item.id === lead.id)
          if (match) onUpdate(match)
        } catch { /* Keep the original send error visible. */ }
      }
    } finally { setBusy(false); setConfirm(false) }
  }

  return <Modal label="Lead details" drawer onClose={onClose}>
    <header className="drawer-head">
      <span className={'service-icon ' + verticals[lead.vertical].color}><Service size={22}/></span>
      <h2>{lead.name}</h2>
      <p>{[verticals[lead.vertical].title, lead.company || lead.city].filter(Boolean).join(' · ')}</p>
    </header>
    <div className="detail-summary">
      <div><small>Lead score</small><strong>{lead.score}<span> / 100</span></strong></div>
      <label>Status<select disabled={busy} value={lead.status} onChange={event =>
        void update('/status', 'PATCH', { status: event.target.value })}>
        {statuses.map(status => <option key={status}>{status}</option>)}
      </select></label>
    </div>
    {lead.urgent && <p className="notice">Priority home care or equipment follow-up</p>}
    <section className="detail-section">
      <h3>Contact details</h3>
      {lead.source_url && <p><a className="underline" href={lead.source_url} target="_blank" rel="noreferrer">
        View listing on OpenStreetMap
      </a></p>}
      <p>{[lead.phone, lead.email].filter(Boolean).join(' · ') || 'No public phone or email listed.'}</p>
      {(lead.address || lead.city) && <p>{lead.address || lead.city}</p>}
      {lead.website_listed !== undefined && <p className="break-all">
        {lead.website_listed ? 'Website listed · ' + lead.website : 'No website listed on OpenStreetMap.'}
      </p>}
      <p>{[lead.locality, lead.budget, lead.property_type,
        lead.timeline_days == null ? '' : lead.timeline_days + ' days'].filter(Boolean).join(' · ')}</p>
    </section>
    {lead.audit && <section className="detail-section">
      <h3>Website audit report</h3>
      <ul>{lead.audit.findings.map(finding => <li key={finding}>{finding}</li>)}</ul>
      {([['HTTPS', lead.audit.https], ['HTTP', lead.audit.http]] as const).map(([protocol, check]) =>
        check?.final_url && <p className="break-all" key={protocol}>{protocol} → {check.final_url}</p>)}
    </section>}
    {(!lead.audit || lead.pain_points.length === 0) && <section className="detail-section">
      <h3>{['web_design', 'software_sales'].includes(lead.vertical) ? 'Pain points' : 'Qualification details'}</h3>
      {lead.pain_points.length ? <ul>{lead.pain_points.map((point, idx) => <li key={idx}>{point}</li>)}</ul>
        : <p>No additional details identified.</p>}
    </section>}
    <section className="detail-section">
      <h3>Outreach draft</h3>
      <label>Subject<input value={subject} readOnly={protectedLead} maxLength={150}
        onChange={event => { setSubject(event.target.value); setConfirm(false) }}/></label>
      <label>Message<textarea rows={6} value={message} readOnly={protectedLead} maxLength={1800}
        onChange={event => { setMessage(event.target.value); setConfirm(false) }}/></label>
      <div className="actions">
        {whatsapp && <a className="button primary" href={whatsapp} target="_blank" rel="noreferrer">
          <MessageCircle size={17}/> Send on WhatsApp <ArrowUpRight size={15}/>
        </a>}
        <button className="button" disabled={!message.trim()} onClick={async () => {
          try { await navigator.clipboard.writeText(subject + '\n\n' + message); setNotice('Email draft copied.') }
          catch { setNotice('Clipboard unavailable. Select and copy the draft text.') }
        }}><Copy size={16}/> Copy email</button>
        {smtp && lead.email && lead.email_state === 'unsent' && !confirm &&
          <button className="button" disabled={!message.trim() || !subject.trim() || busy}
            onClick={() => setConfirm(true)}><Mail size={17}/> Send email</button>}
      </div>
      {confirm && <div className="notice">
        <p>Send this draft to <strong>{lead.email}</strong>?</p>
        <div className="actions">
          <button className="button primary" disabled={busy}
            onClick={() => void update('/send-email', 'POST', { approve: true, subject, message })}>
            Approve &amp; Send Email
          </button>
          <button className="button" disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
        </div>
      </div>}
      {lead.email_state === 'pending' && <p>Email outcome pending verification with your email provider.</p>}
      {lead.email_state === 'sent' && <p>Email sent.</p>}
      {notice && <p role="status" className="notice">{notice}</p>}
    </section>
  </Modal>
}

function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem('lead-desk-token') || '')
  const [leads, setLeads] = useState<Lead[]>([])
  const [smtp, setSmtp] = useState(false)
  const [vertical, setVertical] = useState<Vertical | ''>('')
  const [status, setStatus] = useState<Status | ''>('')
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<number>()
  const [modal, setModal] = useState<ModalKind>()
  const [location, setLocation] = useState('All India')
  const [notice, setNotice] = useState('')
  const [modalError, setModalError] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)

  async function refresh(accessToken: string, signal?: AbortSignal) {
    const data = await api<{leads: Lead[]; smtp_enabled: boolean}>('/leads', accessToken, { signal })
    setLeads(data.leads)
    setSmtp(data.smtp_enabled)
  }

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setNotice('')
    refresh(token, controller.signal).catch(error => {
      if (!controller.signal.aborted) { setLeads([]); setNotice(errorText(error)) }
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [token])

  async function submit(path: string, body: BodyInit) {
    setBusy(true)
    setModalError('')
    try {
      const result = await api<Lead | {leads: Lead[]}>('/webhook/' + path, token, { method: 'POST', body })
      const results = 'leads' in result ? result.leads : [result]
      const added = results.filter(lead => !lead.deduplicated).length
      await refresh(token)
      setNotice(added + ' added · ' + (results.length - added) + ' duplicates')
      setModal(undefined)
    } catch (error) { setModalError(errorText(error)) }
    finally { setBusy(false) }
  }

  async function findLeads(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setModalError('')
    try {
      const result = await api<{ added: number; duplicates: number }>('/leads/discover', token, {
        method: 'POST',
        body: JSON.stringify({
          location: location === 'custom' ? String(form.get('customLocation')).trim() : location,
          vertical: form.get('vertical'),
          limit: Number(form.get('limit')),
        }),
      })
      const summary = result.added + ' leads added · ' + result.duplicates + ' duplicates skipped'
      setModal(undefined)
      try {
        await refresh(token)
        setNotice(summary)
      } catch {
        setNotice(summary + '. Refresh the page to update the queue.')
      }
    } catch (error) { setModalError(errorText(error)) }
    finally { setBusy(false) }
  }

  function open(kind: ModalKind) {
    setModalError('')
    if (kind === 'discover') setLocation('All India')
    setModal(kind)
  }

  function saveToken(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = String(new FormData(event.currentTarget).get('token') ?? '').trim()
    sessionStorage.setItem('lead-desk-token', value)
    setToken(value)
    setModal(undefined)
  }

  const filtered = leads.filter(lead =>
    (!vertical || lead.vertical === vertical) && (!status || lead.status === status) &&
    [lead.name, lead.company, lead.phone, lead.email].some(value =>
      value?.toLowerCase().includes(query.trim().toLowerCase())))
  const current = leads.find(lead => lead.id === selected)
  const hotCount = leads.filter(lead => lead.hot).length
  const mean = leads.length ? Math.round(leads.reduce((total, lead) => total + lead.score, 0) / leads.length) : 0
  const rate = (key: Vertical) => {
    const group = leads.filter(lead => lead.vertical === key)
    return group.length ? Math.round(group.filter(lead => lead.status !== 'new').length * 100 / group.length) + '%' : '—'
  }

  return <div className="shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-icon"><Bolt size={21} fill="currentColor"/></span>
        <span>Lead Desk<small>Lead management</small></span></div>
      <nav aria-label="Lead verticals">
        <div className="nav-label">Workspace</div>
        <button className={!vertical ? 'active' : ''} onClick={() => setVertical('')}>
          <LayoutGrid size={18}/> Overview
        </button>
        <div className="nav-label services-label">Service verticals</div>
        {serviceKeys.map(key => {
          const { icon: Icon, title } = verticals[key]
          return <button key={key} className={vertical === key ? 'active' : ''} onClick={() => setVertical(key)}>
            <Icon size={18}/> {title}
          </button>
        })}
      </nav>
      <button className="access" onClick={() => open('access')}><KeyRound size={17}/> Dashboard access</button>
    </aside>
    <main>
      <div className="topbar"><LayoutGrid size={16}/> Workspace <ChevronRight size={14}/>
        <strong>{vertical ? verticals[vertical].title : 'Overview'}</strong></div>
      <div className="content">
        <header className="page-head">
          <div><h1>Lead overview</h1><p>Review, qualify, and follow up on your leads.</p></div>
          <div className="actions">
            <button className="button" onClick={() => open('import')}><Upload size={17}/> Import leads</button>
            <button className="button" onClick={() => open('discover')}><Search size={17}/> Find free leads</button>
            <button className="button primary" onClick={() => open('simulator')}><FlaskConical size={17}/> Test simulator</button>
          </div>
        </header>
        <section className="metrics" aria-label="Lead metrics">
          {[[Users, 'Total leads', leads.length, 'violet'], [Flame, 'HOT leads', hotCount, 'rose'],
            [Gauge, 'Average score', mean, 'blue']].map(([Metric, label, value, color]) => {
            const Icon = Metric as typeof Users
            return <article className="metric" key={String(label)}>
              <span className={'service-icon ' + color}><Icon size={19}/></span>
              <div><p>{String(label)}</p><strong>{String(value)}</strong></div>
            </article>
          })}
        </section>
        <section className="rates" aria-label="Qualified rate by vertical">
          <h2><Target size={17}/> Qualified rate by vertical <span title="Leads advanced to qualified, contacted, or closed"><CircleHelp size={14}/></span></h2>
          <div>{serviceKeys.map(key => <button key={key} onClick={() => setVertical(key)}>
            <span>{verticals[key].title}</span><strong>{rate(key)}</strong>
          </button>)}</div>
        </section>
        <section className="queue" aria-label="Lead queue">
          <div className="queue-header">
            <div><h2>Lead queue <span>{filtered.length}</span></h2><p>Priority care and equipment requests appear first.</p></div>
            <div className="filters">
              <label className="search"><Search size={16}/><input placeholder="Search leads" aria-label="Search leads"
                value={query} onChange={event => setQuery(event.target.value)}/></label>
              <select aria-label="Service vertical" value={vertical}
                onChange={event => setVertical(event.target.value as Vertical | '')}>
                <option value="">All verticals</option>
                {serviceKeys.map(key => <option key={key} value={key}>{verticals[key].title}</option>)}
              </select>
              <select aria-label="Lead status" value={status}
                onChange={event => setStatus(event.target.value as Status | '')}>
                <option value="">All statuses</option>
                {statuses.map(value => <option key={value}>{value}</option>)}
              </select>
            </div>
          </div>
          {notice && <p className="notice queue-notice" role="status">{notice}</p>}
          <div className="table-scroll">
            <table>
              <thead><tr><th>Lead</th><th>Service vertical</th><th>Score <ArrowDown size={13}/></th>
                <th>Status</th><th>Added</th><th><span className="sr-only">Open lead</span></th></tr></thead>
              <tbody>{filtered.map(lead => {
                const { icon: Icon, title, color } = verticals[lead.vertical]
                return <tr key={lead.id} onClick={() => setSelected(lead.id)}>
                  <td><div className="lead-name"><span className={'avatar ' + color}>{lead.name.slice(0, 2).toUpperCase()}</span>
                    <div><strong>{lead.name}</strong><small>{lead.company || lead.email || lead.phone}</small></div>
                  </div></td>
                  <td><span className="vertical-cell"><Icon size={15}/>{title}</span></td>
                  <td><span className={'score ' + (lead.hot ? 'hot' : '')}>{lead.score}</span>
                    {lead.urgent && <span className="urgent">Urgent</span>}</td>
                  <td><span className={'status ' + lead.status}>{lead.status}</span></td>
                  <td className="date">{new Date(lead.created_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}</td>
                  <td><button className="icon-button" aria-label={'Open ' + lead.name}
                    onClick={() => setSelected(lead.id)}><ChevronRight size={17}/></button></td>
                </tr>
              })}</tbody>
            </table>
            {!filtered.length && <div className="empty">
              <span className="service-icon violet"><Users size={22}/></span>
              <h3>{loading ? 'Loading leads…' : leads.length ? 'No matching leads' : 'No leads yet'}</h3>
              {!loading && !leads.length && <p>Add a sample lead or import a B2B list to get started.</p>}
              {!loading && !leads.length && <button className="button" onClick={() => open('simulator')}>
                <FlaskConical size={16}/> Open simulator
              </button>}
            </div>}
          </div>
        </section>
      </div>
    </main>
    {current && <LeadDrawer key={current.id} lead={current} token={token} smtp={smtp}
      onClose={() => setSelected(undefined)} onUpdate={updated =>
        setLeads(items => items.map(item => item.id === updated.id ? updated : item))}/>}
    {modal && <Modal label={modalTitles[modal]} onClose={() => { if (!busy) setModal(undefined) }}>
      {modal === 'simulator' && <>
        <h2>Test lead simulator</h2><p>Run a sample through any of the five services.</p>
        <div className="sample-list">{serviceKeys.map(key => {
          const { icon: Icon, title, color } = verticals[key]
          return <button key={key} disabled={busy}
            onClick={() => void submit('lead', JSON.stringify({ vertical: key, ...samples[key] }))}>
            <span className={'service-icon ' + color}><Icon size={18}/></span>{title}<ChevronRight size={17}/>
          </button>
        })}</div>
      </>}
      {modal === 'import' && <>
        <h2>Import leads</h2><p>Upload up to 10 web design or software sales leads in a CSV or JSON file.</p>
        <form onSubmit={event => { event.preventDefault(); void submit('leads/batch', new FormData(event.currentTarget)) }}>
          <label>Choose a file<input type="file" name="file" accept=".csv,.json" required/></label>
          <p className="hint">Include a vertical, name, and either a phone number or email address.</p>
          <button className="button primary" disabled={busy}><Upload size={17}/> Upload leads</button>
        </form>
      </>}
      {modal === 'discover' && <>
        <h2>Find free leads</h2>
        <p>Search public business listings from <a className="underline" href="https://www.openstreetmap.org/copyright"
          target="_blank" rel="noreferrer">© OpenStreetMap contributors</a>.</p>
        <form onSubmit={findLeads}>
          <label>Location<select value={location} onChange={event => setLocation(event.target.value)}>
            {discoveryLocations.map(item => <option key={item}>{item}</option>)}
            <option value="custom">Other city or state</option>
          </select></label>
          {location === 'custom' && <label>Indian city or state<input name="customLocation"
            minLength={2} maxLength={80} required/></label>}
          <label>Vertical<select name="vertical" defaultValue={verticals[vertical || 'real_estate'].title}>
            {serviceKeys.map(key => <option key={key}>{verticals[key].title}</option>)}
          </select></label>
          <label>Count<input type="number" name="limit" defaultValue={15} min={5} max={25} required/></label>
          <button className="button primary" disabled={busy}><Search size={17}/> Find leads</button>
        </form>
      </>}
      {modal === 'access' && <>
        <h2>Dashboard access</h2><p>Enter the dashboard token configured for this deployment.</p>
        <form onSubmit={saveToken}><label>Access token<input name="token" type="password" defaultValue={token}/></label>
          <button className="button primary"><KeyRound size={17}/> Save token</button>
        </form>
      </>}
      {busy && <p role="status">Processing leads…</p>}
      {modalError && <p className="notice" role="alert">{modalError}</p>}
    </Modal>}
  </div>
}

createRoot(document.getElementById('root')!).render(<App/>)

