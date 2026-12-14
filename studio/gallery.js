'use strict'
const $ = id => document.getElementById(id)
const player = document.querySelector('video')
let initial = new URLSearchParams(location.search).get('video')
// Роль файла в проекте: готовый билд, черновик, технический (репетиции, raw, промежуточные).
const baseName=p=>String(p).split(/[\\/]/).pop()
function videoRole(v){
  const id=String(v.id||v.path||''), name=baseName(id)
  if(v.file) return 'variant'
  if(id==='showtime.mp4') return 'build'
  if(/^draft-/.test(name)) return 'draft'
  if(id.includes('/')||/^(raw|edited-|rehearsal|preview|showtime-)/.test(name)) return 'tech'
  return 'other'
}
const ROLE_LABELS={build:'Готовый билд',draft:'Черновик',tech:'Технический',variant:'Вариант',other:'Запись'}
const seconds = v => Number(v.duration ?? v.info?.duration ?? 0).toFixed(2)+' с'
const summary = v => [v.external?'Файл':ROLE_LABELS[videoRole(v)],seconds(v),
  v.audit_passed===true?'Проверен':v.audit_passed===false?'Ошибка аудита':''].filter(Boolean).join(' · ')
const jsonPost = data => ({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
async function request(url,options){
  let response
  try{response=await fetch(url,options)}
  catch{throw Error('Studio не отвечает. Проверьте, что сервер запущен (./studio/start.sh)')}
  const data=await response.json().catch(()=>null)
  if(!response.ok) throw Error(data?.error||response.statusText||'Ошибка сервера '+response.status)
  if(data===null) throw Error('Неожиданный ответ сервера')
  return data
}
const post=(url,data)=>request(url,jsonPost(data))
function button(text, action){
  const el=document.createElement('button')
  el.textContent=text
  el.onclick=action
  return el
}

let external=[],videos=[],current,variant,snapshot,busy=false,generation=0
let screen='home',homeKey='',recentKey='',knownProjects=[],toastTimer=0
const source=()=>videos.find(v=>v.path===$('source').value)
const sources=()=>videos.filter(v=>!v.external&&!v.file&&v.run_id===$('run').value)
function videoRow(v,child){
  const b=button(v.name,()=>select(v))
  b.className=(child?'child ':'')+'role-'+videoRole(v)
  const role=videoRole(v)
  if(role==='build'||role==='draft'){const tag=document.createElement('span');tag.className='tag';tag.textContent=ROLE_LABELS[role];b.append(tag)}
  const note=document.createElement('small')
  note.textContent=summary(v)
  b.append(note)
  b.title=v.path
  b.setAttribute('aria-current',String(v===current))
  return b
}
let techOpen=false
// Дерево: запись → её варианты. Технические файлы убраны в сворачиваемую группу.
function library(){
  const query=$('filter').value.trim().toLowerCase()
  const inProject=videos.filter(v=>v.run_id===$('run').value)
  const hit=v=>v.name.toLowerCase().includes(query)
  const roots=inProject.filter(v=>!v.file)
  const kidsOf=root=>inProject.filter(v=>v.file&&v.master===root.path)
  const rank={build:0,draft:1,other:2,tech:3}
  const rows=root=>{
    const kids=kidsOf(root)
    const shownKids=hit(root)?kids:kids.filter(hit)
    return !hit(root)&&!shownKids.length?[]:[videoRow(root,false),...shownKids.map(kid=>videoRow(kid,true))]
  }
  const main=[],tech=[]
  for(const root of [...roots].sort((a,b)=>rank[videoRole(a)]-rank[videoRole(b)]))
    (videoRole(root)==='tech'?tech:main).push(...rows(root))
  const nodes=[...main]
  const techCount=tech.filter(n=>n.classList.contains('role-tech')).length
  if(techCount){
    const group=document.createElement('details')
    group.className='tech-group'
    group.open=techOpen||Boolean(query)||videoRole(current||{})==='tech'
    group.ontoggle=()=>{if(!query)techOpen=group.open}
    const title=document.createElement('summary')
    title.textContent='Технические файлы · '+techCount
    group.append(title,...tech)
    nodes.push(group)
  }
  const lost=inProject.filter(v=>v.file&&!roots.some(root=>root.path===v.master)&&hit(v))
  if(lost.length){
    const h=document.createElement('h3')
    h.textContent='Варианты без исходника · '+lost.length
    nodes.push(h,...lost.map(v=>videoRow(v,false)))
  }
  $('items').replaceChildren(...(nodes.length?nodes:[emptyNote(inProject.length?'Нет совпадений':'В этом проекте пока нет видео')]))
}
$('filter').oninput=library

function setSource(path){
  const items=sources()
  const active=items.find(v=>v.path===path)
  $('source').replaceChildren(...items.map(v=>new Option(v.id,v.path)))
  if(!active) $('source').prepend(new Option('Выберите исходник',''))
  $('source').value=active?.path||''
  $('time').max=Math.max(0,(active?.duration||0)-1/60)
  controls()
}
$('run').onchange=()=>{const own=videos.filter(v=>v.run_id===$('run').value);select(own.find(v=>!v.file)||own[0])}
$('source').onchange=()=>{if(source())select(source());else controls()}
function select(v,keep=false){
  if(!v) return
  const position=keep?player.currentTime:0, resume=keep&&!player.paused
  const rate=player.playbackRate
  current=v
  $('run').value=v.run_id
  setSource(v.external?null:v.file?v.master:v.path)
  showVideo()
  if(v.file) variant=v
  else if(!keep) variant=videos.find(item=>item.master===v.path)
  const other=v.file?source():variant
  $('compare').hidden=!other
  $('compare').textContent=v.file?'Показать мастер':'К варианту'
  $('compare').onclick=()=>select(other,true)
  const src=v.url||'/media?'+new URLSearchParams({p:v.path,v:v.sha256||''})
  player.onloadedmetadata=()=>{
    player.currentTime=Math.min(position,player.duration)
    player.playbackRate=rate
    if(resume) player.play().catch(()=>{})
  }
  player.src=src
  $('download').href=src
  $('download').download=v.name
  $('title').textContent=v.name
  $('project').textContent=v.run_id
  $('path').textContent=v.path
  $('sha').textContent='SHA-256 · '+(v.sha256||'—')
  $('spec').textContent=[summary(v),v.resolution||[v.info?.width,v.info?.height].join(' × '),
    v.audio||v.info?.audio||'Без звука',v.zoom&&((v.zoom.zoom||1.42)+'×'),
    v.sound_preset&&v.sound_preset+' '+Math.round((v.volume??1)*100)+'%',v.background&&'Фон '+v.background.split('/').pop(),v.size_mb&&v.size_mb+' МБ'].filter(Boolean).join('  ·  ')
  $('spec').className=v.audit_passed===false?'bad':'muted'
  $('link').hidden=Boolean(v.external)
  if(screen==='library') history.replaceState(null,'',videoUrl(v))
  updateCrumbs()
  library()
}
async function refresh(target){
  if($('ai').open&&!target)return
  const token=++generation
  const data=await request('/api/works')
  if(token!==generation&&!target) return
  const next=JSON.stringify(data)
  if(next===snapshot&&!target) return
  snapshot=next
  $('status').textContent=''
  const projects=data.runs.filter(r=>r.videos.length)
  videos=[...projects.flatMap(r=>r.videos.map(v=>({...v,name:v.id,run_id:r.run_id,edit:r.edit}))
    .sort((a,b)=>Number(b.id==='showtime.mp4')-Number(a.id==='showtime.mp4'))),
    ...data.exports.map(v=>({...v,path:v.file,name:v.name+'.mp4'})),...external]
  renderRunOptions()
  if(!videos.length){
    current=null
    setSource(null)
    showVideo()
    player.removeAttribute('src')
    player.load()
    $('project').textContent='Видео нет'
    $('title').textContent='Нажмите «Папки» и выберите папку с проектами'
    for(const id of ['spec','path','sha']) $(id).textContent=''
    $('compare').hidden=true
    $('download').removeAttribute('href')
    library()
    return
  }
  const v=videos.find(v=>v.path===(target||current?.path||initial))||videos[0]
  if(v.path===current?.path&&v.sha256===current.sha256&&!target){
    current=v
    setSource(v.external?null:v.file?v.master:v.path)
    if(!source())showVideo()
    library()
  }else select(v)
}

let mode='original'
const gradients=[
  ['#37345d','#d39596'],['#24459e','#8edcfa'],['#184837','#c6eeb9'],
  ['#b54244','#ffd087'],['#553791','#c4b8ff'],['#111827','#728198'],
  ['#fa97b6','#ffcfa6'],['#f1e8c5','#8ec8c0'],['#623e65','#f17f71'],
  ['#18251e','#89ae63'],['#156779','#7b65bb'],['#cfd5e5','#f9f6f1']
]
const solids=['#131416','#414855','#989da8','#d2d4d7','#f3eee5','#ffffff',
  '#573d89','#3164ba','#13776d','#b9dc82','#f6bd70','#df7b89']
const isSquare=v=>{
  const [n,d=1]=String(v?.fps).split('/').map(Number)
  return v?.resolution==='1920x1920'&&n/d===60
}
const camera=()=>!$('zoom').disabled&&Number($('zoom').value)>1
const gain=()=>Number($('volume').value)/100
function background(){
  if(mode==='transparent')return 'transparent'
  if(mode==='solid') return $('topColor').value
  if(mode==='gradient') return $('topColor').value+':'+$('bottomColor').value+'@'+$('angle').value
  if(mode==='image') return $('picture').value.trim()
  return null
}
function recipe(){
  return {run:$('run').value,master:source().id,
    zoom:camera()?{zoom:Number($('zoom').value),focus:$('focus').value}:null,
    sound:Boolean($('preset').value),preset:$('preset').value||'soft',volume:gain(),background:background()}
}
function setColors(a,b){
  $('topColor').value=a
  if(b) $('bottomColor').value=b
  for(const side of ['top','bottom']) syncHex(side)
}
function syncHex(side){
  $(side+'Hex').value=$(side+'Color').value.toUpperCase()
  $(side+'Hex').setCustomValidity('')
}
function palette(){
  const gradient=mode==='gradient'
  const colors=gradient?gradients:solids.map(c=>[c])
  $('palette').replaceChildren(...colors.map(([a,b])=>{
    const swatch=button('',()=>{setColors(a,b);edit()})
    swatch.title=b?a+' → '+b:a
    swatch.setAttribute('aria-label',swatch.title)
    swatch.style.background=b?'linear-gradient('+$('angle').value+'deg,'+a+','+b+')':a
    swatch.setAttribute('aria-pressed',String(a===$('topColor').value&&(!b||b===$('bottomColor').value)))
    return swatch
  }))
}
function controls(){
  const v=source(), square=isSquare(v), custom=square&&v.id==='showtime.mp4'&&v.edit?.stage!==false
  const noEvents=Boolean(v)&&v.edit?.events===false
  if(!custom)mode='original'
  $('soundSettings').hidden=mode==='transparent'
  $('link').hidden=!current||Boolean(current.external)
  $('download').hidden=!current
  $('png').hidden=!custom||mode==='transparent'
  $('sourceInfo').textContent=current?.external?'Отдельный MP4. Для монтажа откройте проект или создайте задание для ИИ.':!v?'Выберите MP4 проекта':v.resolution+' · '+seconds(v)+(square?' · 60 fps':' · Зум требует 1920×1920 и 60 fps')
  const noStage=square&&v?.id==='showtime.mp4'&&v.edit?.stage===false
  $('bgHint').textContent=mode==='transparent'?'Выберите кадр на шкале времени. Шахматная сетка не попадёт в PNG.':custom?'':noStage?'В проекте ещё нет слоёв сцены (stage/device-layer.png, screen-mask.png) и отчёта рендера. Их готовит ИИ на этапе монтажа: нажмите «Продолжить с ИИ» в проекте.':'Для замены фона нужен мастер showtime.mp4 с исходными слоями.'
  $('zoom').disabled=!square
  // Без файла нажатий камера не может ехать к тапам, остаётся «Статика».
  for(const option of $('focus').options)option.disabled=noEvents&&option.value!=='static'
  if(noEvents)$('focus').value='static'
  $('focus').disabled=!camera()
  $('amount').value=camera()?Number($('zoom').value).toFixed(2)+'×':'Выкл.'
  $('preset').disabled=noEvents
  if(noEvents)$('preset').value=''
  $('eventsHint').textContent=noEvents?'В проекте нет файла нажатий (events.json) и геометрии сцены: доступна только камера «Статика», звук кликов и движение к нажатиям недоступны. Файлы готовит ИИ на этапе монтажа: нажмите «Продолжить с ИИ» в проекте.':''
  for(const el of document.querySelectorAll('[data-mode]')){
    el.disabled=!custom
    el.setAttribute('aria-pressed',String(el.dataset.mode===mode))
  }
  $('colors').hidden=!['solid','gradient'].includes(mode)
  for(const id of ['swap','second','rotation']) $(id).hidden=mode!=='gradient'
  $('imagePath').hidden=mode!=='image'
  $('degrees').value=$('angle').value+'°'
  if(!$('colors').hidden) palette()
  $('level').value=$('volume').value+'%'
  $('soundPanel').hidden=!$('preset').value
  const valid=v&&background()!==''&&($('colors').hidden||($('topHex').validity.valid&&(mode!=='gradient'||$('bottomHex').validity.valid)))
  $('preview').disabled=!valid
  $('render').disabled=busy||!valid||(!camera()&&!$('preset').value&&!background())
  $('render').textContent=mode==='transparent'?'Скачать PNG':busy?'Рендер и проверка…':'Создать вариант'
}
for(const el of document.querySelectorAll('[data-mode]')) el.onclick=()=>{mode=el.dataset.mode;edit()}
for(const side of ['top','bottom']){
  const hex=$(side+'Hex'),color=$(side+'Color')
  color.oninput=()=>{syncHex(side);edit()}
  hex.oninput=()=>{
    const ok=/^#?[0-9a-f]{6}$/i.test(hex.value)
    hex.setCustomValidity(ok?'':'Введите 6 цифр HEX')
    if(ok) color.value='#'+hex.value.replace('#','')
    edit()
  }
  hex.onblur=()=>{syncHex(side);controls()}
}
$('swap').onclick=()=>{setColors($('bottomColor').value,$('topColor').value);edit()}
$('reset').onclick=()=>{
  mode='original'
  for(const id of ['zoom','angle','picture','volume']) $(id).value=$(id).defaultValue
  for(const id of ['focus','preset']) $(id).selectedIndex=0
  setColors(...gradients[0])
  edit()
}
setColors(...gradients[0])
for(const id of ['zoom','angle','focus','picture','time']) $(id).oninput=()=>edit()
for(const id of ['preset','volume']) $(id).oninput=controls

let timer,activeRequest,frameUrl
function view(preview){
  clearTimeout(timer)
  activeRequest?.abort()
  $('playback').setAttribute('aria-pressed',String(!preview))
  $('preview').setAttribute('aria-pressed',String(preview))
  document.querySelector('.stage').classList.toggle('alpha',preview&&mode==='transparent')
  $('fileInfo').hidden=player.hidden=preview
  $('frame').hidden=$('scrub').hidden=!preview
  $('loading').className=''
  $('compare').hidden=preview||!(current?.file?source():variant)
  $('loading').textContent=''
}
function showVideo(){
  view(false)
  $('frame').removeAttribute('src')
  if(frameUrl)URL.revokeObjectURL(frameUrl)
  frameUrl=null
}
function edit(){
  controls()
  if($('preview').disabled){showVideo();return}
  if(!player.hidden){
    player.pause()
    $('time').value=player.currentTime
  }
  view(true)
  $('stamp').value=Number($('time').value).toFixed(2)+' / '+seconds(source())
  $('previewLabel').textContent='Кадр из '+source().id+' с текущими настройками'
  $('loading').textContent='Обновление…'
  timer=setTimeout(loadFrame,150)
}
async function loadFrame(){
  const job=new AbortController()
  activeRequest=job
  try{
    const payload={...recipe(),time:Number($('time').value)}
    const response=await fetch('/api/preview',{...jsonPost(payload),signal:job.signal})
    if(!response.ok)throw Error((await response.json()).error)
    const blob=await response.blob()
    if(job.signal.aborted)return
    if(frameUrl) URL.revokeObjectURL(frameUrl)
    frameUrl=URL.createObjectURL(blob)
    $('frame').src=frameUrl
    $('frame').hidden=false
    $('loading').className=''
    $('loading').textContent=''
  }catch(error){
    if(job.signal.aborted)return
    $('frame').removeAttribute('src')
    $('frame').hidden=true
    $('loading').className='bad'
    $('loading').textContent='Предпросмотр недоступен: '+error.message
  }
}
$('preview').onclick=edit
$('playback').onclick=()=>{
  if(player.hidden&&player.readyState>=1)player.currentTime=Number($('time').value)
  showVideo()
}
const sample=new Audio()
$('listen').onclick=()=>{
  sample.src='/api/sound?'+new URLSearchParams({preset:$('preset').value,volume:gain(),zoom:camera()?1:0})
  sample.play().catch(error=>{$('notice').textContent=error.message})
}
$('render').onclick=async()=>{
  if(mode==='transparent')return downloadFrame()
  busy=true
  controls()
  $('notice').textContent='Обработка '+source().id+'…'
  try{
    const result=await post('/api/render',recipe())
    $('filter').value=''
    await refresh(result.file)
    $('notice').textContent=result.audit?.passed?'Готово. Видео прошло проверку.':'Вариант создан. Проверьте отчёт аудита.'
  }catch(error){$('notice').textContent=error.message}
  finally{busy=false;controls()}
}

let previous={},directory,folderKey,folderToken=0
const fields={runs:'Проект или папка проектов',exports:'Готовые варианты'}
for(const [key,label] of Object.entries(fields)){
  const title=document.createElement('label'),line=document.createElement('div'),input=document.createElement('input')
  title.textContent=label
  title.htmlFor=input.id=key
  input.type='text'
  line.className='row'
  const native=button('Finder',()=>choose(native,key))
  native.hidden=true
  native.dataset.pick=key
  line.append(input,button('Обзор',()=>{
    folderKey=key
    $('browseTitle').textContent=label
    $('browser').showModal()
    browse(input.value.trim())
  }),native)
  $('folderFields').append(title,line)
}
async function readFolders(){
  previous=await request('/api/folders')
  for(const node of document.querySelectorAll('[data-pick]'))node.hidden=!previous.picker
}
async function choose(node,key){
  node.disabled=true
  try{
    const result=await post('/api/choose',{image:key==='picture'})
    if(result.path){
      $(key).value=result.path
      if(key==='picture')edit()
    }
  }catch(error){$(key==='picture'?'notice':'foldersError').textContent=error.message}
  finally{node.disabled=false}
}
const imageButton=document.querySelector('[data-pick="picture"]')
imageButton.onclick=()=>choose(imageButton,'picture')
function drawFolders(){
  const query=$('searchFolder').value.toLowerCase()
  const list=directory.folders.filter(name=>name.toLowerCase().includes(query))
  $('directories').replaceChildren(...list.map(name=>button(name,()=>browse((directory.path==='/'?'':directory.path)+'/'+name))))
  if(folderKey==='video'){
    for(const name of directory.videos.filter(name=>name.toLowerCase().includes(query))){
      const file=button(name,()=>openVideo((directory.path==='/'?'':directory.path)+'/'+name))
      file.className='movie'
      $('directories').append(file)
    }
  }
  if(!$('directories').childElementCount)$('directories').textContent=query?'Нет совпадений':'Вложенных папок нет'
  $('directories').scrollTop=0
}
async function browse(path){
  const token=++folderToken
  $('directories').replaceChildren()
  $('location').textContent=path
  $('folderState').textContent='Чтение папки…'
  $('searchFolder').value=''
  $('use').disabled=$('up').disabled=$('searchFolder').disabled=true
  try{
    const info=await post('/api/browse',{path})
    if(token!==folderToken)return
    directory=info
    $('location').textContent=info.path
    $('use').disabled=$('searchFolder').disabled=false
    $('up').disabled=!info.parent
    $('searchFolder').placeholder=folderKey==='video'?'Найти папку или MP4':'Найти подпапку'
    $('folderState').textContent=folderKey==='video'?'Видео MP4 в папке: '+info.videos.length:folderKey==='exports'?'Варианты будут сохранены в подпапках проектов.':
      info.run?'Найден проект ShowTime':info.projects?'Найдено проектов: '+info.projects:'Проектов с run.json здесь нет'
    drawFolders()
  }catch(error){if(token===folderToken)$('folderState').textContent=error.message}
}
$('searchFolder').oninput=drawFolders
$('up').onclick=()=>browse(directory.parent)
$('home').onclick=()=>browse('')
$('back').onclick=()=>$('browser').close()
$('use').onclick=()=>{
  $(folderKey).value=directory.path
  $('browser').close()
}
$('folders').onclick=async()=>{
  $('foldersError').textContent=''
  try{
    await readFolders()
    for(const key of Object.keys(fields))$(key).value=previous[key]
    $('paths').showModal()
  }catch(error){$('status').textContent=error.message}
}
$('cancel').onclick=()=>$('paths').close()
$('save').onclick=async()=>{
  const changes={}
  for(const key of Object.keys(fields))if($(key).value!==previous[key])changes[key]=$(key).value
  try{
    if(Object.keys(changes).length) await post('/api/folders',changes)
    $('paths').close()
    $('filter').value=''
    snapshot=null
    await refresh()
  }catch(error){$($('paths').open?'foldersError':'status').textContent=error.message}
}
readFolders().catch(()=>{})
const dialog=$('diagnostics')
$('link').onclick=async()=>{
  try{await navigator.clipboard.writeText(location.href);$('status').textContent='Локальная ссылка скопирована'}
  catch{$('status').textContent=location.href}
}
$('diagnose').onclick=async()=>{
  dialog.showModal()
  $('checks').textContent='Проверяем…'
  try{
    const {checks}=await request('/api/doctor')
    $('checks').replaceChildren(...checks.map(c=>{
      const p=document.createElement('p')
      p.className=c.status==='ok'?'good':'bad'
      p.textContent=c.name+' · '+c.detail+' '+(c.fix||'')
      return p
    }))
  }catch(error){$('checks').textContent=error.message}
}
$('close').onclick=()=>dialog.close()
async function poll(){
  try{if(!snapshot||!document.hidden) await refresh()}
  catch(error){$('status').textContent='Ошибка обновления · '+error.message}
  finally{setTimeout(poll,4000)}
}

async function openVideo(path){
  try{
    let v=videos.find(item=>item.path===path)
    if(!v){
      const data=await post('/api/select-video',{path})
      v={...data,external:true,name:data.path.split('/').pop(),run_id:'Отдельное видео'}
      external=[v,...external.filter(item=>item.path!==v.path)].slice(0,20)
      videos=[...videos.filter(item=>!item.external),...external]
    }
    $('browser').close()
    $('filter').value=''
    select(v)
  }catch(error){$('folderState').textContent=error.message}
}
$('openVideo').onclick=async()=>{
  folderKey='video'
  $('browseTitle').textContent='Открыть MP4'
  $('use').hidden=true
  $('browser').showModal()
  $('finderVideo').hidden=!previous.picker
  await browse(source()?.path.slice(0,-source().id.length)||previous.runs||'')
}
$('finderVideo').onclick=async()=>{
  try{
    const {path}=await post('/api/choose',{video:true})
    if(path)await openVideo(path)
  }catch(error){$('folderState').textContent=error.message}
}
$('browser').onclose=()=>{
  $('use').hidden=false
  $('finderVideo').hidden=true
}
const frameTime=()=>player.hidden?Number($('time').value):Number(player.currentTime.toFixed(3))
async function downloadFrame(){
  const time=frameTime()
  const input=source()
  if(!input)return
  if($('png').disabled)return
  $('png').disabled=true
  $('loading').textContent='Подготовка PNG…'
  try{
    const response=await fetch('/api/png',jsonPost({...recipe(),time}))
    if(!response.ok)throw Error((await response.json()).error)
    const file=URL.createObjectURL(await response.blob())
    const a=document.createElement('a')
    a.href=file
    a.download=input.run_id+'-'+time.toFixed(2)+'s.png'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(file),30000)
    $('loading').textContent=''
  }catch(error){$('loading').textContent=error.message}
  finally{$('png').disabled=false}
}
$('png').onclick=downloadFrame

// Как подключить Studio к агенту по MCP. Пути берутся с сервера, поэтому команда рабочая на этом Mac.
let mcpInfo=null
function mcpPreamble(en){
  const command=mcpInfo?.command||'claude mcp add --scope user showtime-studio -- <python> <путь к studio/mcp_server.py>'
  return en
    ?'Work with Studio only through the MCP server “showtime-studio”. Before you start, make sure its tools (doctor, get_folders, list_works, render_variant, export_png, audit_video) exist in your session. If they do not, the server is not connected: stop, tell the user right away and do not look for a workaround. The user needs to run in a terminal:\n'+command+'\nand open a new agent session.'
    :'Работайте со Studio только через MCP-сервер «showtime-studio». Перед началом убедитесь, что его инструменты (doctor, get_folders, list_works, render_variant, export_png, audit_video) есть в вашей сессии. Если их нет, сервер не подключён: остановитесь, сразу скажите об этом пользователю и не ищите обходных путей. Пользователю нужно выполнить в терминале:\n'+command+'\nи открыть новую сессию агента.'
}
function promptText(){
  const en=$('language').value==='en'
  const tr=(ru,eng)=>en?eng:ru
  const goal=$('goal').value
  const settings=source()?recipe():null
  const folderSpec=JSON.stringify({runs:previous.runs,exports:previous.exports})
  const lines=[
    mcpPreamble(en),
    tr('Выполни задачу на этом компьютере через MCP showtime-studio. Сохрани оригиналы и существующие экспорты.',
       'Complete this task locally using the showtime-studio MCP server. Preserve the originals and existing exports.'),
    tr('Сначала вызови doctor и get_folders. Рабочие папки','Start with doctor and get_folders. Working folders')+' '+folderSpec,
  ]
  if(goal!=='discover')lines.push(tr('Выбранное видео','Selected video')+' '+JSON.stringify(current.path))
  if(goal==='discover'){
    lines.push(tr('Проверь доступность указанных папок. Вызови list_works и сопоставь найденные проекты с run.json и showtime.mp4. Если медиатека пуста, укажи причину и предложи подходящую папку. Не перемещай файлы. Верни список доступных исходников и ссылку preview_url.',
      'Check access to the specified folders. Call list_works and verify the projects against run.json and showtime.mp4. If the library is empty, explain why and suggest the correct folder. Leave files in place. Return available sources and preview_url.'))
  }else if(goal==='audit'){
    lines.push(tr('Проверь видео через audit_video с аргументами','Check the video via audit_video with')+' '+JSON.stringify({path:current.path}),
      tr('Верни статус, причины ошибок, параметры видео и звука. Не меняй видео.',
         'Report status, failures, video and audio properties. Leave the video unchanged.'))
  }else if(goal==='prepare'){
    lines.push(tr('Проверь формат, разрешение, длительность и звук. Найди связанный проект через list_works. Проверь run.json, события нажатий, геометрию и слои сцены.',
      'Inspect format, dimensions, duration and sound. Find the associated project via list_works. Check run.json, tap events, geometry and stage layers.'),
      tr('Подготовь монтажную копию в папке экспорта без перезаписи. Если исходных данных для эффектов нет, укажи, что нужно получить. Не выдумывай координаты нажатий.',
         'Prepare a separate editing copy under the export directory without overwriting files. Identify any missing input needed for effects. Never guess tap coordinates.'))
  }else{
    lines.push(tr('Если папки отличаются, вызови set_folders с путями выше. Через list_works проверь, что исходник точно совпадает с файлом',
       'If the folders differ, use set_folders with the paths above. Use list_works to verify that the source exactly matches')+' '+JSON.stringify(source().path))
    if(goal==='png'){
      const args={run:settings.run,zoom:settings.zoom,time:frameTime(),background:settings.background||'transparent'}
      lines.push(tr('Сохрани кадр через','Save the frame via')+' export_png '+JSON.stringify(args),
        tr('Проверь размер PNG и альфа-канал. Верни путь и SHA-256.','Verify PNG size and alpha. Return the file path and SHA-256.'))
    }else{
      if(!settings.background)delete settings.background
      lines.push(tr('Создай новый вариант через','Create a new variant via')+' render_variant '+JSON.stringify({...settings,audit:true}),
        tr('Проверь audit.passed, длительность и звук. Верни путь MP4, gallery_url и замечания аудита.',
           'Check audit.passed, duration and audio. Return the MP4 path, gallery_url and audit findings.'))
    }
  }
  return lines.join('\n\n')
}
function updatePrompt(){
  $('copyState').textContent=''
  $('message').value=promptText()
}
$('agent').onclick=async()=>{
  try{
    await readFolders()
    mcpInfo=await workspace('mcp').catch(()=>null)
    const options=$('goal').options
    options[0].disabled=!source()||mode==='transparent'||$('render').disabled
    options[1].disabled=source()?.id!=='showtime.mp4'||$('preview').disabled
    options[2].disabled=options[3].disabled=!current
    $('goal').value=!current?'discover':mode==='transparent'&&!options[1].disabled?'png':
      !options[0].disabled?'render':current.external?'prepare':'audit'
    updatePrompt()
    $('ai').showModal()
  }catch(error){$('status').textContent=error.message}
}
$('language').onchange=$('goal').onchange=updatePrompt
$('dismiss').onclick=()=>$('ai').close()
$('copyPrompt').onclick=async()=>{
  try{
    await navigator.clipboard.writeText($('message').value)
    $('copyState').textContent='Скопировано'
  }catch{
    $('message').select()
    $('copyState').textContent='Скопируйте выделенный текст'
  }
}

poll()

// ---------- Мастер «Новое видео» ----------
let devList=[],appList=[],savedPlans=[],activePlan=null,wizardWarned=false
let captureWatch=null,captureBarBusy=false,activeCaptureState='idle'
const prod=(action,data={})=>post('/api/production/'+action,data)
const fmtElapsed=s=>{s=Math.max(0,Math.floor(s));return String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0')}
function setProgress(text,bad=false){$('progress').textContent=text||'';$('progress').className=bad?'bad':''}

async function loadDevices(keep){
  const select=$('devices')
  const previous=keep||select.value
  devList=await prod('devices')
  select.replaceChildren(...devList.map(d=>new Option(d.name+' · '+d.runtime+' · '+(d.state==='Booted'?'запущен':'выключен'),d.id)))
  if(devList.some(d=>d.id===previous)) select.value=previous
  await deviceChanged()
}
async function deviceChanged(){
  const dev=devList.find(d=>d.id===$('devices').value)
  $('boot').hidden=!dev||dev.state==='Booted'
  if(dev&&dev.state==='Booted') await loadApps()
  else { appList=[]; renderApps() }
  validateBrief()
}
async function loadApps(){
  const device=$('devices').value
  try{ appList=await prod('apps',{device}) }
  catch(error){ appList=[]; setProgress(error.message,true) }
  renderApps()
}
function renderApps(){
  const query=$('appSearch').value.trim().toLowerCase()
  const select=$('apps')
  const previous=select.value
  const list=appList.filter(a=>(a.name+' '+a.id).toLowerCase().includes(query))
  select.replaceChildren(...list.map(a=>new Option(a.name+' — '+a.id,a.id)))
  if(list.some(a=>a.id===previous)) select.value=previous
  else if(list.length) select.value=list[0].id
  $('appId').textContent=list.length?('Bundle ID: '+select.value):(appList.length?'Нет совпадений':'Приложения появятся после запуска симулятора')
  validateBrief()
}
function briefPayload(){
  const duration=Number($('duration').value)
  const payload={title:$('projectTitle').value.trim(),scenario:$('scenario').value.trim(),
    device:$('devices').value,app:$('apps').value,layout:$('layout').value,duration,data_policy:$('dataPolicy').value}
  const folder=$('appFolder').value.trim()
  if(folder) payload.app_path=folder
  return payload
}
function validateBrief(){
  const p=briefPayload()
  const ok=Boolean(p.title&&p.scenario&&p.device&&p.app&&Number.isInteger(p.duration)&&p.duration>=5&&p.duration<=180)
  $('saveBrief').disabled=!ok
  return ok
}
for(const id of ['projectTitle','scenario','layout','duration','appFolder']) $(id).oninput=validateBrief
$('appSearch').oninput=renderApps
$('devices').onchange=deviceChanged
$('apps').onchange=renderApps
$('reloadDevices').onclick=async()=>{ try{ await loadDevices(true); setProgress('Список симуляторов обновлён') }catch(error){ setProgress(error.message,true) } }
$('boot').onclick=async()=>{
  const device=$('devices').value
  if(!device)return
  $('boot').disabled=true; setProgress('Запуск симулятора… это может занять до минуты')
  try{
    await prod('boot',{device})
    await loadDevices(device)
    setProgress('Симулятор запущен')
  }catch(error){ setProgress(error.message,true) }
  finally{ $('boot').disabled=false }
}
$('pickCode').onclick=async()=>{
  try{ const r=await post('/api/choose',{}); if(r.path)$('appFolder').value=r.path; validateBrief() }
  catch(error){ setProgress(error.message,true) }
}

function wizardMode(mode){
  const create=mode==='create'
  $('wizTitle').textContent=create?'Новое видео':'Запись вручную'
  $('briefForm').hidden=!create
  $('plans').hidden=create
}
async function openManual(id){
  setProgress(''); wizardWarned=false; $('record').textContent='Начать запись'
  wizardMode('manual')
  $('plan').hidden=true
  $('wizard').showModal()
  await loadPlans(id)
}

async function loadPlans(selectId){
  try{ savedPlans=await prod('projects') }
  catch(error){ setProgress(error.message,true); return }
  const select=$('saved')
  select.replaceChildren(...savedPlans.map(p=>new Option(p.brief.title||p.id,p.id)))
  if(!savedPlans.length){
    $('plan').hidden=true
    setProgress('У этого проекта нет сценария Studio. Ручная запись доступна только для проектов, созданных в Studio.')
    return
  }
  const wanted=savedPlans.find(p=>p.id===(selectId||activePlan?.id))?.id||savedPlans[0].id
  select.value=wanted
  showPlan(savedPlans.find(p=>p.id===wanted))
}
function showPlan(project){
  if(!project)return
  activePlan=project
  const b=project.brief
  $('plan').hidden=false
  $('deviceSummary').textContent=(b.device_name||'Симулятор')+' ('+b.device+') · '+b.app_name+' ('+b.app+')'
  $('story').textContent=b.scenario
  $('planPath').textContent='Проект: '+project.path
  $('saved').value=project.id
  $('destination').textContent='Проект создан: '+project.path
  setProgress('')
  updateCaptureBar(activeCaptureState)
}
$('saved').onchange=()=>{ showPlan(savedPlans.find(p=>p.id===$('saved').value)) }

$('briefForm').onsubmit=async event=>{
  event.preventDefault()
  if(!validateBrief())return
  $('saveBrief').disabled=true
  setProgress('Создаю проект…')
  try{
    const project=await prod('create',briefPayload())
    snapshot=null
    $('projectTitle').value=''
    $('scenario').value=''
    $('wizard').close()
    await fetchProjects().catch(()=>{})
    navigate('?'+new URLSearchParams({project:project.id}))
    refresh().catch(()=>{})
  }catch(error){ setProgress(error.message,true) }
  finally{ validateBrief() }
}

$('launch').onclick=async()=>{
  if(!activePlan)return
  $('launch').disabled=true
  setProgress('Открываю приложение на симуляторе…')
  try{
    const r=await prod('launch',{id:activePlan.id})
    setProgress(r.window?'Приложение открыто.':'Приложение запущено (окно Simulator недоступно в этой версии Xcode).')
  }catch(error){ setProgress(error.message,true) }
  finally{ $('launch').disabled=false }
}
$('record').onclick=async()=>{
  if(!activePlan)return
  if(!wizardWarned){
    wizardWarned=true
    $('record').textContent='Подтвердить запись'
    setProgress('Запись захватит весь экран выбранного симулятора, без микрофона. Подготовьте нужный экран в приложении и нажмите «Подтвердить запись». Остановить запись можно кнопкой внизу страницы или автоматически по лимиту '+activePlan.brief.duration+' с.')
    return
  }
  $('record').disabled=true
  try{
    const st=await prod('record',{id:activePlan.id,confirm:true})
    wizardWarned=false
    $('record').textContent='Начать запись'
    $('wizard').close()
    startCaptureWatch(st)
  }catch(error){ wizardWarned=false; $('record').textContent='Начать запись'; setProgress(error.message,true) }
  finally{ $('record').disabled=false }
}

function updateCaptureBar(st){
  activeCaptureState=st?.state||'idle'
  const active=activeCaptureState==='recording'||activeCaptureState==='finishing'
  $('captureBar').hidden=!active
  if(!active)return
  $('elapsed').textContent=activeCaptureState==='recording'
    ? '● Запись · '+fmtElapsed(st.elapsed||0)
    : 'Завершаем запись…'
  $('stop').disabled=activeCaptureState!=='recording'
}
function stopCaptureWatch(){ if(captureWatch){clearInterval(captureWatch);captureWatch=null} }
async function captureTick(){
  try{
    const st=await prod('status')
    updateCaptureBar(st)
    if(st.state==='ready'){
      stopCaptureWatch()
      $('filter').value=''
      await refresh(st.file)
      $('status').textContent='Черновик сохранён: '+st.file.split('/').pop()
      notify('Черновик сохранён: '+st.file.split('/').pop())
    }else if(st.state==='error'){
      stopCaptureWatch()
      $('status').textContent='Ошибка записи: '+(st.error||'неизвестная ошибка')
      notify('Ошибка записи: '+(st.error||'неизвестная ошибка'),true)
    }
  }catch(error){
    stopCaptureWatch()
    $('status').textContent='Потеряна связь со Studio: '+error.message
  }
}
function startCaptureWatch(st){
  updateCaptureBar(st)
  stopCaptureWatch()
  captureWatch=setInterval(captureTick,500)
  captureTick()
}
$('stop').onclick=async()=>{
  if(captureBarBusy)return
  captureBarBusy=true
  $('stop').disabled=true
  try{ const st=await prod('stop'); updateCaptureBar(st) }
  catch(error){ $('status').textContent=error.message }
  finally{ captureBarBusy=false }
}
$('exitWizard').onclick=()=>$('wizard').close()
$('newVideo').onclick=async()=>{
  setProgress(''); wizardWarned=false; $('record').textContent='Начать запись'
  wizardMode('create')
  $('wizard').showModal()
  try{ await readFolders(); $('destination').textContent='Проект будет создан в папке: '+previous.runs }catch{}
  try{ await loadDevices(true) }catch(error){ setProgress(error.message,true) }
}

prod('status').then(st=>{ if(st&&(st.state==='recording'||st.state==='finishing')) startCaptureWatch(st); else if(st) updateCaptureBar(st) }).catch(()=>{})

// ---------- Проекты Studio: навигация, главная, страница проекта ----------
const STATUS_LABELS={planning:'Планирование',preparing:'Подготовка','ready-to-record':'Готов к записи',recorded:'Записано',editing:'Монтаж',rendered:'Отрендерено',delivered:'Передано'}
const ACTOR_LABELS={user:'Вы',agent:'ИИ',studio:'Studio'}
const STAGE_ORDER=Object.keys(STATUS_LABELS)
const pageState={id:null,key:'',token:0,timer:0,lang:'ru',tab:'notes'}
const workspace=(action,data={})=>post('/api/workspace/'+action,data)
const plural=(n,one,few,many)=>n%10===1&&n%100!==11?one:n%10>=2&&n%10<=4&&(n%100<10||n%100>=20)?few:many
const clock=t=>{const d=new Date(t);return isNaN(d)?'':String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0')}
const dateTime=t=>{const d=new Date(t);return isNaN(d)?'':d.toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})}
const timeAt=s=>Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0')
const fileName=p=>String(p).split(/[\\/]/).pop()
const emptyNote=text=>{const p=document.createElement('p');p.className='muted';p.textContent=text;return p}
const statusLabel=s=>STATUS_LABELS[s]||s||'Без статуса'
const projectFor=v=>v?knownProjects.find(p=>p.id===v.run_id):undefined
const projectName=id=>knownProjects.find(p=>p.id===id)?.title||id
const projectUrl=id=>'?'+new URLSearchParams({project:id})
const videoUrl=v=>v.external?location.pathname:'?'+new URLSearchParams({video:v.path})
const byRecent=(a,b)=>String(b.last_activity||b.updated).localeCompare(String(a.last_activity||a.updated))

function notify(text,bad=false){
  $('toast').textContent=text
  $('toast').className=bad?'bad':''
  clearTimeout(toastTimer)
  toastTimer=setTimeout(()=>{$('toast').textContent=''},bad?9000:5000)
}

// Навигация: один адрес — один экран. «Назад» в браузере работает как в обычном приложении.
function navigate(url,replace=false){
  if(url!==location.pathname+location.search)(replace?history.replaceState:history.pushState).call(history,null,'',url)
  route()
}
function route(){
  const query=new URLSearchParams(location.search)
  const id=query.get('project'), path=query.get('video')
  if(id){setView('project');openProjectPage(id)}
  else if(path){
    initial=path
    setView('library')
    const v=videos.find(item=>item.path===path)
    if(v)select(v)
  }else setView('home')
}
window.onpopstate=route
function setView(name){
  if(screen==='project'&&name!=='project'){
    clearInterval(pageState.timer)
    pageState.id=null
    pageState.key=''
    $('pjPromptBox').open&&$('pjPromptBox').close()
  }
  const changed=screen!==name
  screen=name
  $('homeScreen').hidden=name!=='home'
  $('projectPage').hidden=name!=='project'
  document.querySelector('main').hidden=name!=='library'
  $('openProjects').setAttribute('aria-current',String(name==='home'))
  if(changed)$('content').scrollTop=0
  if(name!=='project')document.title='Showtime Studio'
  if(name==='home'){homeKey='';loadHome()}
  if(name==='library')updateCrumbs()
  renderRecent()
}

// Список проектов: источник для главной, боковой панели и хлебных крошек.
async function fetchProjects(){
  knownProjects=await workspace('list')
  renderRecent()
  updateCrumbs()
  renderRunOptions()
  return knownProjects
}
function renderRecent(){
  const list=[...knownProjects].sort(byRecent).slice(0,8)
  const key=JSON.stringify([list.map(p=>[p.id,p.title,p.status,p.open_feedback]),screen,pageState.id])
  if(key===recentKey)return
  recentKey=key
  $('recent').replaceChildren(...(list.length?list.map(p=>{
    const item=button('',()=>navigate(projectUrl(p.id)))
    const dot=document.createElement('i')
    dot.className='dot'+(p.open_feedback>0?' warn':['rendered','delivered'].includes(p.status)?' on':'')
    const name=document.createElement('span')
    name.textContent=p.title
    item.append(dot,name)
    item.title=p.title+' · '+statusLabel(p.status)
    item.setAttribute('aria-current',String(screen==='project'&&pageState.id===p.id))
    return item
  }):[emptyNote('Проектов пока нет')]))
}
function renderRunOptions(){
  const ids=[...new Set(videos.map(v=>v.run_id))]
  const key=JSON.stringify(ids.map(id=>[id,projectName(id)]))
  if(key===$('run').dataset.key)return
  $('run').dataset.key=key
  const previous=$('run').value
  $('run').replaceChildren(...ids.map(id=>new Option(projectName(id),id)))
  if(ids.includes(previous))$('run').value=previous
  else if(current&&ids.includes(current.run_id))$('run').value=current.run_id
}
function updateCrumbs(){
  const project=projectFor(current)
  $('crumbProject').textContent=project?project.title:''
  $('crumbProject').onclick=()=>project&&navigate(projectUrl(project.id))
  $('crumbFile').textContent=current?(project?'':current.run_id+' › ')+current.name:''
  $('noteBtn').disabled=!project||!current
}

// ---------- Главная: проекты ----------
function projectCard(project){
  const card=button('',()=>navigate(projectUrl(project.id)))
  card.className='home-card'
  const title=document.createElement('strong')
  title.textContent=project.title
  const chip=document.createElement('span')
  chip.className='chip'
  chip.textContent=statusLabel(project.status)
  const stage=STAGE_ORDER.indexOf(project.status)
  const bar=document.createElement('span')
  bar.className='bar-stages'
  bar.setAttribute('role','img')
  bar.setAttribute('aria-label',stage<0?'Стадия не указана':'Стадия '+(stage+1)+' из '+STAGE_ORDER.length)
  for(let i=0;i<STAGE_ORDER.length;i++){
    const part=document.createElement('i')
    if(i<=stage)part.className='on'
    bar.append(part)
  }
  const next=document.createElement('small')
  next.className='next'
  next.textContent=project.next_step||'Шаг не указан'
  const foot=document.createElement('span')
  foot.className='home-foot'
  const when=document.createElement('small')
  when.textContent=dateTime(project.last_activity||project.updated)||''
  foot.append(when)
  if(project.open_feedback>0){
    const badge=document.createElement('span')
    badge.className='badge'
    badge.textContent=project.open_feedback+' '+plural(project.open_feedback,'замечание','замечания','замечаний')
    foot.prepend(badge)
  }
  if(!project.studio){
    const tag=document.createElement('small')
    tag.textContent='из showtime'
    foot.append(tag)
  }
  card.append(chip,title,bar,next,foot)
  return card
}
async function loadHome(){
  if(screen!=='home')return
  try{
    const list=await fetchProjects()
    if(screen!=='home')return
    const query=$('homeFilter').value.trim().toLowerCase()
    const shown=list.filter(p=>(p.title+' '+p.id).toLowerCase().includes(query)).sort(byRecent)
    const key=JSON.stringify([shown,query])
    $('homeState').className=''
    $('homeState').textContent=list.length?(shown.length?'':'Нет совпадений'):'Проектов пока нет. Создайте первый кнопкой «Новое видео» или проверьте папку проектов в «Папки».'
    if(key===homeKey)return
    homeKey=key
    const create=button('',()=>$('newVideo').click())
    create.className='home-card create'
    const plus=document.createElement('strong')
    plus.textContent='+ Новое видео'
    const hint=document.createElement('small')
    hint.textContent='Выберите приложение, опишите сценарий и передайте ИИ'
    create.append(plus,hint)
    $('homeGrid').replaceChildren(create,...shown.map(projectCard))
  }catch(error){
    $('homeState').textContent=error.message
    $('homeState').className='bad'
  }
}
setInterval(()=>{if(screen==='home'&&!document.hidden)loadHome();else if(!document.hidden)fetchProjects().catch(()=>{})},4000)
$('homeFilter').oninput=()=>loadHome()
$('openProjects').onclick=()=>navigate(location.pathname)
$('homeLink').onclick=()=>navigate(location.pathname)

// ---------- Страница проекта ----------
function setPageState(text,bad=false){
  $('pjState').textContent=text
  $('pjState').className=bad?'bad':''
}
function setPjTab(tab){
  pageState.tab=tab
  for(const item of document.querySelectorAll('#pjTabs button'))item.setAttribute('aria-pressed',String(item.dataset.tab===tab))
  $('pjNotesPane').hidden=tab!=='notes'
  $('pjDecisionsPane').hidden=tab!=='decisions'
  $('pjActivity').hidden=tab!=='events'
}
for(const item of document.querySelectorAll('#pjTabs button'))item.onclick=()=>setPjTab(item.dataset.tab)
async function openProjectPage(id){
  if(pageState.id===id)return loadProject()
  pageState.id=id
  pageState.key=''
  pageState.token++
  $('pjId').textContent=id
  $('pjTitle').textContent='Загружаем проект…'
  $('pjChip').textContent=''
  $('pjBlocked').hidden=true
  for(const box of ['pjStages','pjFiles','pjActivity','pjFeedback','pjActions','pjDecisions'])$(box).replaceChildren()
  $('pjNext').textContent=''
  $('pjNotesTab').textContent='Замечания'
  setPjTab('notes')
  setPageState('')
  renderRecent()
  clearInterval(pageState.timer)
  pageState.timer=setInterval(()=>{if(!document.hidden)loadProject()},4000)
  await loadProject()
}
async function loadProject(){
  const id=pageState.id, token=++pageState.token
  if(!id)return
  try{
    const data=await workspace('get',{id})
    if(token!==pageState.token||id!==pageState.id)return
    const key=JSON.stringify(data)+videos.map(v=>v.path).join('\n')
    if(key===pageState.key)return
    pageState.key=key
    renderProject(data)
  }catch(error){
    if(token!==pageState.token||id!==pageState.id)return
    if(!pageState.key){
      $('pjTitle').textContent='Не удалось открыть проект'
      $('pjNext').textContent=error.message
      $('pjActions').replaceChildren(button('К списку проектов',()=>navigate(location.pathname)))
    }else setPageState(error.message,true)
  }
}
// Перерисовка списка: при обновлении лента прилипает к низу, только если пользователь там и был.
function keepScroll(box,nodes,follow){
  const top=box.scrollTop, atBottom=box.scrollHeight-box.clientHeight-top<24
  box.replaceChildren(...nodes)
  box.scrollTop=follow&&atBottom?box.scrollHeight:top
}
// В редакторе проект открывается с мастера: рядом сразу видны его варианты.
const isMaster=v=>videoRole(v)==='build'
function bestVideo(d){
  const ordered=[...d.videos.filter(isMaster),...d.videos.filter(v=>!isMaster(v)&&!v.draft),...d.videos.filter(v=>v.draft),...d.variants.map(v=>({path:v.file}))]
  return ordered[0]
}
function renderActions(d){
  const nodes=[]
  const best=bestVideo(d)
  if(best)nodes.push(button('Открыть в редакторе',()=>navigate(videoUrl(best))))
  if(d.brief&&!['rendered','delivered'].includes(d.status))nodes.push(button('Записать вручную',()=>openManual(d.id)))
  if(nodes[0])nodes[0].className='primary'
  $('pjActions').replaceChildren(...nodes)
}
function renderProject(d){
  $('pjTitle').textContent=d.title
  document.title=d.title+' · Showtime Studio'
  $('pjChip').textContent=statusLabel(d.status)
  $('pjBlocked').textContent=d.blocked?'Заблокировано: '+d.blocked:''
  $('pjBlocked').hidden=!d.blocked
  $('pjStages').replaceChildren(...d.stages.map((name,i)=>{
    const item=document.createElement('li')
    item.textContent=STATUS_LABELS[name]||name
    if(i<d.stage_index)item.className='done'
    if(i===d.stage_index){
      item.className='current'
      item.setAttribute('aria-current','step')
    }
    return item
  }))
  $('pjNext').textContent=d.next_step||'Не указан'
  renderActions(d)
  renderFiles(d)
  keepScroll($('pjActivity'),d.activity.length?d.activity.map(eventRow):[emptyNote('Событий пока нет')],true)
  const open=d.feedback.filter(i=>i.status==='open'), closed=d.feedback.filter(i=>i.status!=='open')
  $('pjNotesTab').textContent='Замечания'+(open.length?' · '+open.length:'')
  const decisions=d.decisions||[]
  $('pjDecisionsTab').textContent='Решения'+(decisions.length?' · '+decisions.length:'')
  keepScroll($('pjDecisions'),decisions.length?[...decisions].reverse().map(decisionRow):[emptyNote('Решений пока нет. Когда вы ответите ИИ в чате (какой аккаунт снимать, принят ли ролик), он сохранит это здесь.')],false)
  keepScroll($('pjFeedback'),open.length+closed.length?[...open,...closed].map(feedbackRow):[emptyNote('Замечаний пока нет')],false)
}
function renderFiles(d){
  const nodes=[]
  const kids=new Set()
  const rank={build:0,draft:1,other:2,tech:3}
  const sorted=[...d.videos].sort((a,b)=>rank[videoRole(a)]-rank[videoRole(b)])
  const add=(file,into)=>{
    const own=d.variants.filter(item=>item.master===file.path)
    own.forEach(item=>kids.add(item))
    into.push(fileButton(file.id,[file.size_mb+' МБ',dateTime(file.modified)].filter(Boolean).join(' · '),file.path,false,videoRole(file)),
      ...own.map(item=>fileButton(item.name,[seconds(item),item.audit_passed===true?'Проверен':item.audit_passed===false?'Ошибка аудита':''].filter(Boolean).join(' · '),item.file,true,'variant')))
  }
  const tech=[]
  for(const file of sorted)add(file,videoRole(file)==='tech'?tech:nodes)
  if(tech.length){
    const group=document.createElement('details')
    group.className='tech-group'
    group.open=techOpen
    group.ontoggle=()=>{techOpen=group.open}
    const title=document.createElement('summary')
    title.textContent='Технические файлы · '+sorted.filter(f=>videoRole(f)==='tech').length
    group.append(title,...tech)
    nodes.push(group)
  }
  const lost=d.variants.filter(item=>!kids.has(item))
  if(lost.length)nodes.push(emptyNote('Варианты без исходника'),...lost.map(item=>fileButton(item.name,seconds(item),item.file,false,'variant')))
  $('pjFiles').replaceChildren(...(nodes.length?nodes:[emptyNote('Видео в папке проекта пока нет. Запишите черновик или передайте проект ИИ.')]))
}
function fileButton(name,note,path,child,role){
  const item=videos.find(v=>v.path===path)
  const row=button(name,()=>navigate(videoUrl(item||{path})))
  row.className=(child?'child ':'')+'role-'+(role||'other')
  if(role&&role!=='variant'){const tag=document.createElement('span');tag.className='tag';tag.textContent=ROLE_LABELS[role];row.append(tag)}
  row.title=path
  const small=document.createElement('small')
  small.textContent=note
  row.append(small)
  return row
}
function eventRow(event){
  const row=document.createElement('div')
  row.className='event'
  const at=document.createElement('time')
  at.textContent=clock(event.time)
  const who=document.createElement('strong')
  who.textContent=ACTOR_LABELS[event.actor]||event.actor
  const text=document.createElement('span')
  text.textContent=event.message
  row.append(at,who,text)
  return row
}
const TOPIC_LABELS={data_policy:'Данные в кадре',acceptance:'Приёмка ролика',preference:'Пожелание'}
const VALUE_LABELS={demo:'демо-аккаунт',current:'текущий аккаунт'}
function decisionRow(item){
  const note=document.createElement('article')
  note.className='note'
  const head=document.createElement('div')
  head.className='note-head'
  const topic=document.createElement('strong')
  topic.textContent=TOPIC_LABELS[item.topic]||item.topic
  const meta=document.createElement('span')
  meta.className='muted'
  meta.textContent=[dateTime(item.time),VALUE_LABELS[item.value]].filter(Boolean).join(' · ')
  head.append(topic,meta)
  const what=document.createElement('p')
  what.textContent=item.summary
  const quote=document.createElement('blockquote')
  quote.textContent=item.quote
  note.append(head,what,quote)
  if(item.file){
    const file=document.createElement('small')
    file.textContent='Файл '+item.file+' · sha256 '+String(item.sha256||'').slice(0,12)
    note.append(file)
  }
  return note
}
function jumpTo(path,at){
  const item=videos.find(v=>v.path===path)
  if(!item){notify('Это видео сейчас недоступно',true);return}
  navigate(videoUrl(item))
  player.addEventListener('loadedmetadata',()=>{player.currentTime=Math.min(at,player.duration||at)},{once:true})
}
function feedbackRow(item){
  const note=document.createElement('article')
  note.className='note'+(item.status==='done'?' closed':'')
  const head=document.createElement('div')
  head.className='note-head'
  const kind=document.createElement('strong')
  kind.textContent=item.kind==='decision'?'Решение':'Замечание'
  const meta=document.createElement('span')
  meta.className='muted'
  meta.textContent=[clock(item.time),item.video?fileName(item.video):''].filter(Boolean).join(' · ')
  head.append(kind,meta)
  const text=document.createElement('p')
  text.textContent=item.text
  note.append(head,text)
  if(item.at!=null&&item.video){
    const jump=button('Кадр '+timeAt(item.at)+' — перейти',()=>jumpTo(item.video,item.at))
    jump.className='jump'
    note.append(jump)
  }
  if(item.status==='done'){
    const closed=document.createElement('small')
    closed.textContent='Готово'+(item.resolution?' · '+item.resolution:'')
    note.append(closed)
  }else note.append(button('Готово',()=>resolveFeedback(item.id)))
  return note
}
async function resolveFeedback(feedbackId){
  try{
    await workspace('resolve',{id:pageState.id,feedback:feedbackId})
    setPageState('Замечание отмечено как готовое')
    pageState.key=''
    await loadProject()
  }catch(error){setPageState(error.message,true)}
}
async function sendFeedback(event){
  event.preventDefault()
  const text=$('pjText').value.trim()
  if(!text||!pageState.id)return
  $('pjSend').disabled=true
  try{
    await workspace('feedback',{id:pageState.id,text,kind:$('pjKind').value})
    if($('pjText').value.trim()===text)$('pjText').value=''
    setPageState('Сохранено в проекте')
    pageState.key=''
    await loadProject()
  }catch(error){setPageState(error.message,true)}
  finally{$('pjSend').disabled=false}
}
async function loadPrompt(){
  if(!pageState.id)return
  $('pjPromptState').textContent='Готовлю промпт…'
  try{
    const {prompt}=await workspace('prompt',{id:pageState.id,lang:pageState.lang})
    $('pjPrompt').value=prompt
    $('pjPromptState').textContent=''
  }catch(error){$('pjPromptState').textContent=error.message}
}
for(const tab of document.querySelectorAll('#pjLang button')){
  tab.onclick=()=>{
    pageState.lang=tab.dataset.lang
    for(const other of document.querySelectorAll('#pjLang button'))other.setAttribute('aria-pressed',String(other===tab))
    loadPrompt()
  }
}
$('pjContinue').onclick=()=>{
  if(!pageState.id)return
  $('pjPrompt').value=''
  $('pjPromptBox').showModal()
  loadPrompt()
}
$('pjPromptClose').onclick=()=>$('pjPromptBox').close()
$('pjCopy').onclick=async()=>{
  try{
    await navigator.clipboard.writeText($('pjPrompt').value)
    $('pjPromptState').textContent='Скопировано'
  }catch{
    $('pjPrompt').select()
    $('pjPromptState').textContent='Скопируйте выделенный текст'
  }
}
$('pjForm').onsubmit=sendFeedback
$('pjClose').onclick=()=>navigate(location.pathname)
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&pageState.id)loadProject()})

// ---------- Замечание к кадру (из редактора) ----------
let quick=null
$('noteBtn').onclick=()=>{
  const project=projectFor(current)
  if(!project||!current)return
  player.pause()
  quick={id:project.id,title:project.title,video:current.path,at:Number(frameTime().toFixed(2))}
  $('qnWhere').textContent='Проект «'+project.title+'» · '+current.name+' · кадр '+timeAt(quick.at)
  $('qnText').value=''
  $('qnState').textContent=''
  $('quickNote').showModal()
}
$('qnClose').onclick=()=>$('quickNote').close()
$('qnForm').onsubmit=async event=>{
  event.preventDefault()
  const text=$('qnText').value.trim()
  if(!text||!quick)return
  $('qnSend').disabled=true
  try{
    await workspace('feedback',{id:quick.id,text,kind:'note',at:quick.at,video:quick.video})
    $('quickNote').close()
    notify('Замечание сохранено в проекте «'+quick.title+'»')
    fetchProjects().catch(()=>{})
  }catch(error){
    $('qnState').textContent=error.message
    $('qnState').className='bad'
  }finally{$('qnSend').disabled=false}
}

fetchProjects().catch(()=>{})
route()
