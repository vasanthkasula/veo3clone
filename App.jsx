
import { useEffect, useState } from 'react';
import axios from 'axios';

const api = axios.create({ baseURL: '/api' });

function App() {
  const [presets, setPresets] = useState({});
  const [scenes, setScenes] = useState([{
    prompt:'', negative_prompt:'', style:'cinematic',
    duration:12, fps:24, target_fps:60, width:768, height:432, steps:40, guidance:7.5,
    image:null, upscale_factor:1, narration_text:'', burn_subtitles:false
  }]);
  const [status,setStatus] = useState('');
  const [videoUrl,setVideoUrl] = useState('');
  const [jobId,setJobId] = useState('');
  const [busy,setBusy] = useState(false);

  useEffect(()=>{ api.get('/presets').then(r=>setPresets(r.data || {})).catch(()=>{}); },[]);

  const addScene = () => setScenes([...scenes, {...scenes[0]}]);
  const updateScene = (i,key,value) => { const copy=[...scenes]; copy[i][key]=value; setScenes(copy); };

  const upload = async(file) => { const fd = new FormData(); fd.append('file', file); const r = await api.post('/upload', fd, { headers: { 'Content-Type': 'multipart/form-data' } }); return r.data.path; };

  const start = async() => {
    setBusy(true); setStatus('preparing...'); setVideoUrl('');
    try{
      const payload = await Promise.all(scenes.map(async s => ({
        prompt: s.prompt, negative_prompt: s.negative_prompt || 'blurry, low quality, distorted, bad anatomy, oversaturated, artifacts',
        style: s.style, duration: Number(s.duration)||12, fps: Number(s.fps)||24, target_fps: Number(s.target_fps)||60,
        width: Number(s.width)||768, height: Number(s.height)||432, steps: Number(s.steps)||40, guidance: Number(s.guidance)||7.5,
        upscale_factor: Number(s.upscale_factor)||1, narration_text: s.narration_text || null, burn_subtitles: !!s.burn_subtitles,
        image_path: s.image ? await upload(s.image) : null
      })));
      const res = await api.post('/generate', { scenes: payload });
      setJobId(res.data.job_id); setStatus('queued'); poll(res.data.job_id);
    }catch(e){ setStatus('error: '+(e.response?.data?.detail||e.message)); setBusy(false); }
  };

  const poll = async(id)=>{
    try{
      const r = await api.get('/jobs/'+id);
      setStatus(`${r.data.status}${r.data.progress ? ` (${Math.round(r.data.progress*100)}%)` : ''}`);
      if(r.data.status==='completed'){ setVideoUrl(r.data.result); setBusy(false); }
      else if(r.data.status==='failed'){ setStatus('failed: '+r.data.error); setBusy(false); }
      else setTimeout(()=>poll(id), 2500);
    }catch(_){ setStatus('poll error'); setBusy(false); }
  };

  return (
    <div style={{ padding:20, fontFamily:'Inter, system-ui, sans-serif' }}>
      <h1>Veo3 Pro (Deployable, OSS)</h1>
      <p>Use style presets for better prompt adherence. Increase steps/guidance for higher quality.</p>
      {scenes.map((s,i)=>(
        <div key={i} style={{ border:'1px solid #ddd', padding:12, borderRadius:12, marginBottom:10 }}>
          <h3>Scene {i+1}</h3>
          <textarea placeholder="Prompt" value={s.prompt} onChange={e=>updateScene(i,'prompt',e.target.value)} style={{width:'100%',height:64}}/>
          <input placeholder="Negative prompt" value={s.negative_prompt} onChange={e=>updateScene(i,'negative_prompt',e.target.value)} style={{width:'100%', marginTop:6}}/>
          <div style={{ display:'flex', gap:8, flexWrap:'wrap', marginTop:6 }}>
            <label>Style
              <select value={s.style} onChange={e=>updateScene(i,'style',e.target.value)}>
                {Object.keys(presets).map(k=><option key={k} value={k}>{k}</option>)}
                {!Object.keys(presets).length && <option value="">(loading)</option>}
              </select>
            </label>
            <label>Duration <input type="number" value={s.duration} onChange={e=>updateScene(i,'duration',e.target.value)} style={{width:90}}/></label>
            <label>FPS <input type="number" value={s.fps} onChange={e=>updateScene(i,'fps',e.target.value)} style={{width:80}}/></label>
            <label>Target FPS <input type="number" value={s.target_fps} onChange={e=>updateScene(i,'target_fps',e.target.value)} style={{width:100}}/></label>
            <label>Width <input type="number" value={s.width} onChange={e=>updateScene(i,'width',e.target.value)} style={{width:90}}/></label>
            <label>Height <input type="number" value={s.height} onChange={e=>updateScene(i,'height',e.target.value)} style={{width:90}}/></label>
            <label>Steps <input type="number" value={s.steps} onChange={e=>updateScene(i,'steps',e.target.value)} style={{width:90}}/></label>
            <label>Guidance <input type="number" step="0.5" value={s.guidance} onChange={e=>updateScene(i,'guidance',e.target.value)} style={{width:90}}/></label>
            <label>Upscale
              <select value={s.upscale_factor} onChange={e=>updateScene(i,'upscale_factor',e.target.value)}>
                <option value={1}>1x</option>
                <option value={2}>2x</option>
              </select>
            </label>
          </div>
          <div style={{marginTop:6}}>
            <input type="file" onChange={e=>updateScene(i,'image',e.target.files[0])}/>
          </div>
          <div style={{marginTop:6}}>
            <input placeholder="Narration text (optional)" value={s.narration_text} onChange={e=>updateScene(i,'narration_text',e.target.value)} style={{width:'100%'}}/>
            <label style={{marginLeft:6}}><input type="checkbox" checked={s.burn_subtitles} onChange={e=>updateScene(i,'burn_subtitles',e.target.checked)}/> Burn subtitles</label>
          </div>
        </div>
      ))}
      <button onClick={addScene}>Add Scene</button>
      <button onClick={start} disabled={busy} style={{marginLeft:8}}>{busy?'Working...':'Generate'}</button>
      <div style={{marginTop:10}}>Status: {status}</div>
      {videoUrl && <div style={{marginTop:16}}>
        <h3>Result</h3>
        <video controls src={videoUrl} style={{maxWidth:'100%'}}/>
        <div>{videoUrl}</div>
      </div>}
    </div>
  );
}

export default App;
