import {useEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {api,defaults,Dataset,Issue,Rules,Run,Workspace} from './api'
import './style.css'

const num=(v:number)=>v.toLocaleString()
const date=(v:number)=>new Date(v*1000).toLocaleString()
const pct=(v:number)=>(v*100).toFixed(1)+'%'
const message=(e:unknown)=>e instanceof Error?e.message:'Unexpected error'

function App(){
  const [credential,setCredential]=useState('')
  const [token,setToken]=useState('')
  const [workspace,setWorkspace]=useState<Workspace|null>(null)
  const [datasets,setDatasets]=useState<Dataset[]>([])
  const [runs,setRuns]=useState<Run[]>([])
  const [selected,setSelected]=useState('')
  const [datasetId,setDatasetId]=useState('')
  const [rules,setRules]=useState<Rules>(defaults)
  const [issues,setIssues]=useState<Issue[]>([])
  const [page,setPage]=useState(0)
  const [runPage,setRunPage]=useState(0)
  const [datasetPage,setDatasetPage]=useState(0)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [file,setFile]=useState<File|null>(null)
  const [view,setView]=useState<'overview'|'datasets'|'runs'>('overview')
  const fileRef=useRef<HTMLInputElement>(null)
  const run=runs.find(r=>r.id===selected)
  const stats=run?.stats
  const operator=workspace?.role==='operator'

  async function connect(e:React.FormEvent){
    e.preventDefault();setBusy(true);setError('')
    try{const me=await api<Workspace>(credential,'/me');setToken(credential);setCredential('');setWorkspace(me)}
    catch(e){setError(message(e))}finally{setBusy(false)}
  }

  useEffect(()=>{
    if(!token)return
    let active=true
    async function refresh(){
      try{
        const [d,r]=await Promise.all([api<Dataset[]>(token,'/datasets?limit=50&offset='+datasetPage*50),api<Run[]>(token,'/runs?limit=20&offset='+runPage*20)])
        if(active){setDatasets(d);setRuns(r);setDatasetId(old=>old||d[0]?.id||'');setSelected(old=>old||r[0]?.id||'')}
      }catch(e){if(active)setError(message(e))}
    }
    refresh();const timer=setInterval(refresh,2000)
    return()=>{active=false;clearInterval(timer)}
  },[token,runPage,datasetPage])

  useEffect(()=>{
    if(!token||!selected)return
    let active=true
    setIssues([])
    api<Issue[]>(token,'/runs/'+selected+'/quarantine?limit=25&offset='+page*25)
      .then(v=>{if(active)setIssues(v)}).catch(e=>{if(active)setError(message(e))})
    return()=>{active=false}
  },[token,selected,page,run?.status])

  async function upload(e:React.FormEvent){
    e.preventDefault();if(!file)return
    setBusy(true);setError('')
    try{const body=new FormData();body.append('file',file)
      const d=await api<Dataset>(token,'/datasets',{method:'POST',body})
      setDatasets(old=>[d,...old]);setDatasetId(d.id);setDatasetPage(0);setFile(null);if(fileRef.current)fileRef.current.value=''
    }catch(e){setError(message(e))}finally{setBusy(false)}
  }

  async function start(e:React.FormEvent){
    e.preventDefault();setBusy(true);setError('')
    try{const r=await api<Run>(token,'/runs',{method:'POST',body:JSON.stringify({dataset_id:datasetId,rules})})
      setRuns(old=>[r,...old]);setRunPage(0);setSelected(r.id);setPage(0);setView('runs')
    }catch(e){setError(message(e))}finally{setBusy(false)}
  }

  function logout(){setToken('');setWorkspace(null);setDatasets([]);setRuns([]);setIssues([]);setSelected('');setDatasetId('');setError('');setPage(0);setRunPage(0);setDatasetPage(0);setView('overview')}

  if(!workspace)return <main className="gate"><section className="login"><div className="brand-mark">DQ</div><h1>Data Quality Observatory</h1><p>Connect to your workspace to monitor dataset quality and validation runs.</p><form onSubmit={connect}><label>Workspace access token<input autoComplete="off" type="password" value={credential} onChange={e=>setCredential(e.target.value)} required placeholder="Paste operator or viewer token"/></label><button disabled={busy}>Connect workspace</button></form>{error&&<div role="alert" className="error">{error}</div>}</section></main>

  function selectRun(id:string){setSelected(id);setPage(0);setView('runs')}
  const successful=runs.filter(r=>r.stats)
  const sum=successful.reduce((acc,r)=>acc+(r.stats?.total||0),0)
  const totalBad=successful.reduce((acc,r)=>acc+(r.stats?.quarantined||0),0)
  const active=runs.filter(r=>r.status==='queued'||r.status==='running').length
  const label=(id:string)=>datasets.find(d=>d.id===id)?.name||id.slice(0,8)
  return <div className="shell">
    <aside><div className="brand"><div className="brand-mark">DQ</div><span>Data Observatory<small>Quality operations</small></span></div>
      <nav>{(['overview','datasets','runs'] as const).map(v=><button key={v} className={view===v?'active':''} onClick={()=>setView(v)}>{v==='overview'?'Overview':v==='datasets'?'Datasets':'Validation runs'}</button>)}</nav>
      <div className="workspace"><small>WORKSPACE</small><strong>{workspace.name}</strong><span>{workspace.role}</span><button onClick={logout}>Disconnect</button></div>
    </aside>
    <main className="content">
      <header><div><p className="eyebrow">{workspace.name}</p><h1>{view==='overview'?'Quality overview':view==='datasets'?'Datasets':'Validation runs'}</h1></div><span className="live"><i/> Refreshes every 2s</span></header>
      {error&&<div className="error" role="alert">{error}<button onClick={()=>setError('')}>Dismiss</button></div>}
      {view==='overview'&&<>
        <div className="cards"><Metric label="Rows checked (listed runs)" value={num(sum)}/><Metric label="Quality pass rate" value={sum?pct(1-totalBad/sum):'—'}/><Metric label="Quarantined records" value={num(totalBad)}/><Metric label="Active runs" value={num(active)}/></div>
        <section className="panel"><h2>Recent quality history</h2>{successful.length===0?<p className="muted">Upload a dataset and start a validation to see quality metrics here.</p>:<div className="history">{successful.slice(0,8).reverse().map(r=><button key={r.id} className="bar-row" onClick={()=>selectRun(r.id)}><span>{label(r.dataset_id)}</span><div className="track"><div className="bar-good" style={{width:pct(1-r.stats!.failure_rate)}}/><div className="bar-bad" style={{width:pct(r.stats!.failure_rate)}}/></div><strong>{pct(1-r.stats!.failure_rate)}</strong></button>)}</div>}</section>
        <section className="panel"><div className="heading"><h2>Quality alerts</h2><button className="secondary" onClick={()=>setView('runs')}>All runs</button></div>{runs.filter(r=>r.stats?.alert||r.status==='failed').length===0?<p className="muted">No alerts in the currently listed runs.</p>:runs.filter(r=>r.stats?.alert||r.status==='failed').map(r=><button className="alert-row" key={r.id} onClick={()=>selectRun(r.id)}><span className="pill failed">Attention</span><strong>{label(r.dataset_id)}</strong><span>{r.error||pct(r.stats!.failure_rate)+' records failed'}</span></button>)}</section>
      </>}
      {view==='datasets'&&<>
        {operator&&<section className="panel"><h2>Upload dataset</h2><p className="muted">Retail orders in CSV or JSON (maximum 25 MiB / 250,000 records).</p><form className="inline-form" onSubmit={upload}><input aria-label="Dataset file" type="file" accept=".csv,.json" ref={fileRef} onChange={e=>setFile(e.target.files?.[0]||null)} required/><button disabled={busy||!file}>Upload dataset</button></form></section>}
        <section className="panel"><h2>Dataset inventory</h2><div className="table-wrap"><table><thead><tr><th>File</th><th>Size</th><th>Uploaded</th><th>SHA-256</th></tr></thead><tbody>{datasets.map(d=><tr key={d.id}><td><strong>{d.name}</strong></td><td>{(d.bytes/1024).toFixed(1)} KB</td><td>{date(d.created_at)}</td><td className="mono" title={d.sha256}>{d.sha256.slice(0,12)}…</td></tr>)}</tbody></table>{!datasets.length&&<p className="muted">No datasets on this page.</p>}</div><div className="pager"><button className="secondary" disabled={!datasetPage} onClick={()=>setDatasetPage(p=>p-1)}>Previous</button><span>Page {datasetPage+1}</span><button className="secondary" disabled={datasets.length<50} onClick={()=>setDatasetPage(p=>p+1)}>Next</button></div></section>
      </>}
      {view==='runs'&&<>
        {operator&&<section className="panel"><h2>New validation run</h2><form onSubmit={start}><div className="rule-grid"><label>Dataset<select required value={datasetId} onChange={e=>setDatasetId(e.target.value)}><option value="">Select dataset</option>{datasets.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>{([['min_quantity','Minimum quantity',1,10000,1],['max_quantity','Maximum quantity',1,10000,1],['max_discount','Maximum discount (0–1)',0,1,.01],['max_failure_rate','Alert threshold (0–1)',0,1,.01]] as const).map(([key,title,min,max,step])=><label key={key}>{title}<input type="number" min={min} max={max} step={step} required value={rules[key]} onChange={e=>setRules({...rules,[key]:Number(e.target.value)})}/></label>)}</div><button disabled={busy||!datasetId}>Start validation</button></form></section>}
        <section className="panel"><h2>Run history</h2><div className="table-wrap"><table><thead><tr><th>Dataset</th><th>Status</th><th>Created</th><th>Rows</th><th>Pass rate</th></tr></thead><tbody>{runs.map(r=><tr key={r.id} className={r.id===selected?'selected':''}><td><button className="table-link" onClick={()=>selectRun(r.id)}>{label(r.dataset_id)}</button></td><td><span className={'pill '+r.status}>{r.status}</span></td><td>{date(r.created_at)}</td><td>{r.stats?num(r.stats.total):'—'}</td><td>{r.stats?pct(1-r.stats.failure_rate):'—'}</td></tr>)}</tbody></table>{!runs.length&&<p className="muted">No validation runs.</p>}</div><div className="pager"><button className="secondary" disabled={!runPage} onClick={()=>{setRunPage(p=>p-1);setSelected('')}}>Previous</button><span>Page {runPage+1}</span><button className="secondary" disabled={runs.length<20} onClick={()=>{setRunPage(p=>p+1);setSelected('')}}>Next</button></div></section>
        {run&&<section className="panel"><div className="heading"><h2>Run details</h2><span className={'pill '+run.status}>{run.status}</span></div><p className="mono muted">{run.id} · attempt {run.attempt||1}</p>{run.error&&<p className="error">{run.error}</p>}{stats&&<><div className="cards detail-cards"><Metric label="Accepted" value={num(stats.valid)}/><Metric label="Duplicates removed" value={num(stats.duplicates)}/><Metric label="Quarantined" value={num(stats.quarantined)}/><Metric label="Validation rows/sec" value={num(Math.round(stats.rows_per_second))}/></div>
          {stats.alert&&<div className="error">Failure rate {pct(stats.failure_rate)} exceeds threshold {pct(run.rules.max_failure_rate)}.</div>}
          <h3>Failure reasons</h3><div className="reason-list">{Object.entries(stats.reason_counts).sort((a,b)=>b[1]-a[1]).map(([k,v])=><div key={k}><span>{k.replaceAll('_',' ')}</span><strong>{num(v)}</strong></div>)}{!Object.keys(stats.reason_counts).length&&<p className="muted">No failed checks.</p>}</div>
          <h3>Quarantine records</h3><div className="table-wrap"><table><thead><tr><th>Record #</th><th>Reasons</th><th>Original record</th></tr></thead><tbody>{issues.map(item=><tr key={item.row_number}><td>{item.row_number}</td><td>{item.reasons.join(', ')}</td><td><details><summary>Inspect JSON</summary><pre>{JSON.stringify(item.record,null,2)}</pre></details></td></tr>)}</tbody></table></div><div className="pager"><button className="secondary" disabled={!page} onClick={()=>setPage(p=>p-1)}>Previous</button><span>Page {page+1}</span><button className="secondary" disabled={(page+1)*25>=stats.quarantined} onClick={()=>setPage(p=>p+1)}>Next</button></div><p className="muted">To reprocess corrected records, upload a corrected file and start a new run. Original evidence is retained.</p></>}</section>}
      </>}
    </main>
  </div>
}
function Metric({label,value}:{label:string,value:string}){return <div className="metric"><span>{label}</span><strong>{value}</strong></div>}

createRoot(document.getElementById('root')!).render(<App/>)
