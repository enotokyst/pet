(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const config = JSON.parse($('designer-config').textContent);
  let doc = config.document, selected = doc.layers[0]?.id, dirty = false, revision = 0, saving = false, uploadTarget = null;
  let tags = {}, activeTag = '';
  let imageBusy = false;
  const clone = value => structuredClone(value);
  const baseStyle = {font_family:'Arial', font_size:18, bold:false, italic:false, underline:false, color:'#202A38', background:'transparent', align:'left'};
  const current = () => doc.layers.find(layer => layer.id === selected);
  const newTextStyle = () => clone(doc.layers.find(layer => layer.binding === 'body')?.style || baseStyle);
  const status = (text, state = '') => {$('design-status').textContent = text; $('design-status').dataset.state = state;};
  const changed = () => {dirty = true; revision++; status('Есть несохранённые изменения', 'dirty');};
  const make = (tag, className, text) => {const el = document.createElement(tag); if(className) el.className=className; if(text !== undefined) el.textContent=text; return el;};
  const label = layer => layer.binding === 'title' ? 'Заголовок' : layer.binding === 'body' ? 'Основной текст' : layer.binding.startsWith('tag:') ? `[${layer.binding.slice(4)}]` : layer.type === 'image' ? 'Изображение' : 'Постоянный текст';
  function geometry(el, layer) {for (const [key, css] of Object.entries({x:'left',y:'top',w:'width',h:'height'})) el.style[css] = `${layer[key]}%`;}
  function typography(el, style, scaled = true) {
    Object.assign(el.style, {fontFamily:style.font_family, fontSize:scaled ? `${style.font_size / 9.6}cqw` : `${style.font_size}px`, fontWeight:style.bold?'700':'400', fontStyle:style.italic?'italic':'normal', textDecoration:style.underline?'underline':'none', color:style.color, backgroundColor:style.background, textAlign:style.align});
  }
  async function api(url, body) {
    const response = await fetch(url, {method:'POST', headers:body instanceof FormData ? {} : {'Content-Type':'application/json'}, body:body instanceof FormData ? body : JSON.stringify(body)});
    let result; try {result=await response.json();} catch (_) {throw new Error('Сервер недоступен. Проверьте подключение и повторите сохранение.');}
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Не удалось выполнить действие. Проверьте данные.');
    return result;
  }
  function select(id) {
    selected=id;
    $('designer-stage').querySelectorAll('.design-layer').forEach(el => el.classList.toggle('selected',el.dataset.id===id));
    $('layer-list').querySelectorAll('button').forEach(el => el.classList.toggle('active',el.dataset.id===id));
    renderProperties(); renderHandles();
  }
  function renderHandles() {
    $('designer-stage').querySelectorAll('.layer-move-handle,.layer-resize-handle').forEach(el=>el.remove());
    const el=[...$('designer-stage').children].find(el=>el.dataset.id===selected);
    if(!el) return;
    for(const resize of [false,true]) {
      const button=make('button',resize?'layer-resize-handle':'layer-move-handle',resize?'':'↔');
      button.type='button'; button.setAttribute('aria-label',resize?'Изменить размер слоя':'Переместить слой');
      button.addEventListener('pointerdown',event=>startDrag(event,resize)); el.append(button);
    }
  }
  function renderStage() {
    const stage=$('designer-stage'); stage.replaceChildren();
    stage.style.backgroundColor=doc.background.color;
    stage.style.backgroundImage=doc.background.image ? `url("${doc.background.image}")` : 'none';
    for(const layer of doc.layers) {
      const el=make('div','design-layer'+(layer.id===selected?' selected':'')); el.dataset.id=layer.id; geometry(el,layer);
      if(layer.type==='text') {
        const content=make('div','design-layer-content',layer.text);
        content.contentEditable='plaintext-only'; content.spellcheck=false; content.setAttribute('role','textbox'); content.setAttribute('aria-label',label(layer));
        if(!layer.text) content.dataset.placeholder=label(layer);
        typography(content,layer.style);
        content.addEventListener('input',()=>{layer.text=content.innerText.replace(/\r\n/g,'\n'); if(selected===layer.id) $('layer-text').value=layer.text; changed(); renderList();});
        el.append(content);
      } else if(layer.src) {const img=make('img'); img.src=layer.src; img.alt='Изображение слоя'; img.draggable=false; img.style.objectFit=layer.fit||'cover'; el.append(img);}
      else el.append(make('div','design-empty-image','Загрузите изображение'));
      el.addEventListener('pointerdown',event=>{if(!event.target.closest('button')) select(layer.id);});
      stage.append(el);
    }
    renderHandles();
  }
  function renderList() {
    $('layer-count').textContent=doc.layers.length; $('layer-list').replaceChildren();
    for(const layer of [...doc.layers].reverse()) {
      const row=make('button','layer-row'+(layer.id===selected?' active':'')); row.type='button'; row.dataset.id=layer.id;
      row.append(make('span','layer-icon',layer.type==='text'?'T':'▧'));
      const text=make('span','layer-row-label'); text.append(make('span','',layer.text?.slice(0,40)||label(layer)),make('small','',label(layer))); row.append(text);
      row.addEventListener('click',()=>select(layer.id)); $('layer-list').append(row);
    }
  }
  function renderProperties() {
    const layer=current(); $('no-selection').hidden=!!layer; $('layer-properties').hidden=!layer;
    ['layer-up','layer-down','duplicate-layer','delete-layer'].forEach(id=>$(id).disabled=!layer);
    if(!layer) return;
    $('text-properties').hidden=layer.type!=='text'; $('image-properties').hidden=layer.type!=='image';
    $('image-fit').value=layer.fit||'cover';
    $('remove-image-background').disabled=imageBusy||!layer.src||layer.background_removed;
    $('restore-image-background').disabled=imageBusy||!layer.original_src||!layer.background_removed;
    const binding=$('layer-binding'); binding.replaceChildren();
    const choices=layer.type==='image' ? [['static','Постоянное изображение'],['image','Изображение слайда']] : [['static','Постоянный текст / декор'],['title','Заголовок слайда'],['body','Основной текст слайда'],...Object.keys(doc.tag_styles).map(tag=>['tag:'+tag,`Тег [${tag}]`])];
    for(const [value,text] of choices) {const option=make('option','',text); option.value=value; binding.append(option);} binding.value=layer.binding;
    $('layer-text').value=layer.text; fillStyle('layer',layer.style);
    for(const key of ['x','y','w','h']) $('layer-'+key).value=Number(layer[key].toFixed(2));
  }
  function fillStyle(prefix,style) {
    for(const [id,key] of Object.entries({font:'font_family',size:'font_size',align:'align',color:'color'})) $(prefix+'-'+id).value=style[key];
    for(const key of ['bold','italic','underline']) $(prefix+'-'+key).checked=style[key];
    $(prefix+'-transparent').checked=style.background==='transparent'; $(prefix+'-fill').value=style.background==='transparent'?'#ffffff':style.background;
  }
  function readStyle(prefix) {
    const style={font_family:$(prefix+'-font').value,font_size:Number($(prefix+'-size').value),align:$(prefix+'-align').value,color:$(prefix+'-color').value,background:$(prefix+'-transparent').checked?'transparent':$(prefix+'-fill').value};
    for(const key of ['bold','italic','underline']) style[key]=$(prefix+'-'+key).checked;
    return style;
  }
  function render() {renderStage();renderList();renderProperties();$('background-color').value=doc.background.color;}
  function add(type='text',binding='static') {
    const layer={id:'layer_'+crypto.randomUUID(),type,binding,x:12,y:34,w:40,h:24,text:type==='text'?'Новый текст':'',src:'',style:binding.startsWith('tag:') ? clone(doc.tag_styles[binding.slice(4)]) : newTextStyle()};
    doc.layers.push(layer);selected=layer.id;changed();render(); return layer;
  }
  function startDrag(event,resize) {
    event.preventDefault(); const layer=current(); if(!layer) return;
    const initial={...layer}, rect=$('designer-stage').getBoundingClientRect(), startX=event.clientX,startY=event.clientY;
    const handle=event.currentTarget, el=handle.parentElement; handle.setPointerCapture(event.pointerId);
    const move=e=>{
      const dx=(e.clientX-startX)/rect.width*100,dy=(e.clientY-startY)/rect.height*100;
      if(resize){layer.w=Math.max(1,Math.min(100-layer.x,initial.w+dx));layer.h=Math.max(1,Math.min(100-layer.y,initial.h+dy));}
      else {layer.x=Math.max(0,Math.min(100-layer.w,initial.x+dx));layer.y=Math.max(0,Math.min(100-layer.h,initial.y+dy));}
      geometry(el,layer);renderProperties();changed();
    };
    const stop=()=>{handle.removeEventListener('pointermove',move);handle.removeEventListener('pointerup',stop);handle.removeEventListener('pointercancel',stop);};
    handle.addEventListener('pointermove',move);handle.addEventListener('pointerup',stop);handle.addEventListener('pointercancel',stop);
  }
  async function save() {
    if(saving || imageBusy) return;
    saving=true; $('save-design').disabled=true; const sentRevision=revision; status('Сохранение…');
    try {
      const result=await api(config.save_url,{document:doc,name:$('design-name')?.value||config.name,...(config.mode==='slide'?{layout_key:config.layout_key}:{is_public:$('design-public').checked})});
      if(config.mode==='layout'&&!config.layout_id) {config.layout_id=result.id;config.save_url='/api/layouts/'+result.id;history.replaceState(null,'',result.edit_url);}
      if(revision===sentRevision){doc=result.document;dirty=false;render();status('Сохранено','saved');}
      else status('Есть новые несохранённые изменения','dirty');
    } catch(error){status(error.message,'error');}
    finally {saving=false;$('save-design').disabled=false;}
  }
  $('save-design').addEventListener('click',save);
  $('design-name')?.addEventListener('input',changed);
  $('design-public')?.addEventListener('change',changed);
  $('add-text').addEventListener('click',()=>add());
  $('add-image').addEventListener('click',()=>{const layer=add('image');uploadTarget=layer.id;$('image-file').click();});
  $('add-tag').addEventListener('click',()=>{
    const tag=activeTag&&doc.tag_styles[activeTag]?activeTag:Object.keys(doc.tag_styles)[0];
    if(!tag){$('open-tags').click();return;} add('text','tag:'+tag);
  });
  $('layer-binding').addEventListener('change',()=>{
    const layer=current(); if(!layer)return;layer.binding=$('layer-binding').value;
    delete layer.generated_from;delete layer.flow_box;delete layer.source_order;
    if(layer.binding.startsWith('tag:')) layer.style=clone(doc.tag_styles[layer.binding.slice(4)]);
    changed();render();
  });
  $('layer-text').addEventListener('input',()=>{if(current()){current().text=$('layer-text').value;changed();renderStage();renderList();}});
  for(const id of ['font','size','align','bold','italic','underline','color','fill','transparent']) $('layer-'+id).addEventListener('input',()=>{if(current()){current().style=readStyle('layer');if(config.mode==='layout'&&current().binding.startsWith('tag:'))doc.tag_styles[current().binding.slice(4)]=clone(current().style);changed();renderStage();}});
  for(const key of ['x','y','w','h']) $('layer-'+key).addEventListener('change',()=>{
    const layer=current(), value=Number($('layer-'+key).value); if(!layer||!Number.isFinite(value))return;
    layer[key]=Math.max(key==='w'||key==='h'?1:0,Math.min(100,value));
    layer.x=Math.min(layer.x,100-layer.w);layer.y=Math.min(layer.y,100-layer.h);
    changed();renderStage();renderProperties();
  });
  for(const [id,delta] of [['layer-up',1],['layer-down',-1]]) $(id).addEventListener('click',()=>{
    const index=doc.layers.findIndex(l=>l.id===selected), other=index+delta;
    if(index>=0&&other>=0&&other<doc.layers.length){[doc.layers[index],doc.layers[other]]=[doc.layers[other],doc.layers[index]];changed();render();}
  });
  $('duplicate-layer').addEventListener('click',()=>{if(!current())return;const layer=clone(current());layer.id='layer_'+crypto.randomUUID();layer.x=Math.min(100-layer.w,layer.x+2);layer.y=Math.min(100-layer.h,layer.y+2);layer.binding='static';delete layer.source_order;delete layer.generated_from;delete layer.flow_box;doc.layers.push(layer);selected=layer.id;changed();render();});
  $('delete-layer').addEventListener('click',()=>{doc.layers=doc.layers.filter(l=>l.id!==selected);selected=doc.layers.at(-1)?.id;changed();render();});
  $('background-color').addEventListener('input',()=>{doc.background.color=$('background-color').value;changed();renderStage();});
  $('remove-background').addEventListener('click',()=>{doc.background.image='';changed();renderStage();});
  $('upload-background').addEventListener('click',()=>{uploadTarget='background';$('image-file').click();});
  $('replace-image').addEventListener('click',()=>{uploadTarget=selected;$('image-file').click();});
  $('clear-image').addEventListener('click',()=>{if(current()){Object.assign(current(),{src:'',original_src:'',background_removed:false});changed();render();}});
  $('image-fit').addEventListener('change',()=>{if(current()){current().fit=$('image-fit').value;changed();renderStage();}});
  $('remove-image-background').addEventListener('click',async()=>{
    const layer=current();if(!layer?.src||imageBusy)return;
    const layerId=layer.id, original=layer.original_src||layer.src;
    imageBusy=true;$('save-design').disabled=true;renderProperties();status('Вырезание фона…');
    try{const result=await api('/api/designer/remove-background',{src:original});const target=doc.layers.find(item=>item.id===layerId);if(target)Object.assign(target,{src:result.url,original_src:original,background_removed:true,fit:'contain'});changed();renderStage();}
    catch(error){status(error.message,'error');}
    finally{imageBusy=false;$('save-design').disabled=false;renderProperties();}
  });
  $('restore-image-background').addEventListener('click',()=>{const layer=current();if(layer?.original_src){layer.src=layer.original_src;layer.background_removed=false;changed();render();}});
  $('image-file').addEventListener('change',async()=>{
    const file=$('image-file').files[0],target=uploadTarget;$('image-file').value='';if(!file)return;
    const removeBackground=target!=='background'&&$('upload-remove-background').checked;
    imageBusy=true;$('save-design').disabled=true;status(removeBackground?'Загрузка и вырезание фона…':'Загрузка изображения…');
    try{const form=new FormData();form.append('file',file);form.append('remove_background',String(removeBackground));const result=await api(config.upload_url,form);
      if(target==='background')doc.background.image=result.url;else{const layer=doc.layers.find(l=>l.id===target);if(layer)Object.assign(layer,{src:result.url,original_src:result.original_url,background_removed:removeBackground,fit:removeBackground?'contain':layer.fit||'cover'});}
      changed();renderStage();
    }catch(error){status(error.message,'error');}
    finally{imageBusy=false;$('save-design').disabled=false;renderProperties();}
  });
  $('designer-stage').addEventListener('keydown',event=>{
    if(event.target.isContentEditable||event.target.tagName==='INPUT')return;
    const deltas={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]},delta=deltas[event.key],layer=current();
    if(delta&&layer){event.preventDefault();const step=event.shiftKey?2:0.2;layer.x=Math.max(0,Math.min(100-layer.w,layer.x+delta[0]*step));layer.y=Math.max(0,Math.min(100-layer.h,layer.y+delta[1]*step));changed();render();$('designer-stage').focus();}
  });
  function renderTags() {
    $('tag-list').replaceChildren();
    for(const tag of Object.keys(tags)){const b=make('button',tag===activeTag?'active':'',`[${tag}]`);b.type='button';b.addEventListener('click',()=>{activeTag=tag;renderTags();});$('tag-list').append(b);}
    $('tag-fields').hidden=!tags[activeTag];if(!tags[activeTag])return;
    fillStyle('tag',tags[activeTag]);$('tag-syntax').textContent=`[${activeTag}]текст[!${activeTag}]`;typography($('tag-sample'),tags[activeTag],false);$('tag-sample').textContent='Пример текста\n    с отступами и переносами';
    $('delete-tag').disabled=['код','code'].includes(activeTag);$('delete-tag').title='Встроенные теги можно настроить, но нельзя удалить';
  }
  $('open-tags').addEventListener('click',()=>{tags=clone(doc.tag_styles);activeTag=Object.keys(tags)[0];$('tag-status').textContent='';renderTags();$('tag-dialog').showModal();});
  for(const id of ['close-tags','cancel-tags']) $(id).addEventListener('click',()=>$('tag-dialog').close());
  $('create-tag').addEventListener('click',()=>{const name=$('new-tag-name').value.trim();if(!/^[\p{L}\p{N}_-]{1,40}$/u.test(name)){$('tag-status').textContent='Имя тега: 1–40 букв, цифр, дефисов или подчёркиваний.';return;}tags[name]=tags[name]||newTextStyle();activeTag=name;$('new-tag-name').value='';$('tag-status').textContent='';renderTags();});
  for(const id of ['font','size','align','bold','italic','underline','color','fill','transparent']) $('tag-'+id).addEventListener('input',()=>{if(!tags[activeTag])return;tags[activeTag]=readStyle('tag');typography($('tag-sample'),tags[activeTag],false);});
  $('delete-tag').addEventListener('click',()=>{if(doc.layers.some(l=>l.binding==='tag:'+activeTag)){$('tag-status').textContent='Сначала измените назначение блоков этого тега на слайде.';return;}delete tags[activeTag];activeTag=Object.keys(tags)[0];renderTags();});
  $('apply-tags').addEventListener('click',async()=>{
    $('apply-tags').disabled=true;
    try{const result=await api(config.tag_styles_url,{tag_styles:tags});doc.tag_styles=result.tag_styles;for(const layer of doc.layers)if(layer.binding.startsWith('tag:')&&doc.tag_styles[layer.binding.slice(4)])layer.style=clone(doc.tag_styles[layer.binding.slice(4)]);changed();render();$('tag-dialog').close();}
    catch(error){$('tag-status').textContent=error.message;}finally{$('apply-tags').disabled=false;}
  });
  $('save-copy').addEventListener('click',()=>{$('copy-name').value=$('design-name')?.value||config.name||'Моя подложка';$('copy-status').textContent='';$('copy-dialog').showModal();});
  for(const id of ['close-copy','cancel-copy']) $(id).addEventListener('click',()=>$('copy-dialog').close());
  $('confirm-copy').addEventListener('click',async()=>{
    $('confirm-copy').disabled=true;try{const result=await api('/api/layouts',{name:$('copy-name').value,document:doc,is_public:$('copy-public').checked});$('copy-status').replaceChildren(document.createTextNode('Подложка создана. '));const link=make('a','','Открыть подложку');link.href=result.edit_url;$('copy-status').append(link);}catch(error){$('copy-status').textContent=error.message;}finally{$('confirm-copy').disabled=false;}
  });
  $('open-layouts').addEventListener('click',()=>{if(imageBusy){status('Дождитесь обработки изображения.','dirty');return;}$('layout-status').textContent='';if(config.layout_key)$('layout-choice').value=config.layout_key;$('layout-dialog').showModal();});
  for(const id of ['close-layouts','cancel-layouts'])$(id).addEventListener('click',()=>$('layout-dialog').close());
  $('apply-layout').addEventListener('click',async()=>{
    $('apply-layout').disabled=true;
    try{const key=$('layout-choice').value,scope=$('layout-scope').value;const result=await api('/api/designer/apply-layout',{document:doc,layout_key:key,scope});doc=result.document;if(scope!=='background')config.layout_key=key;selected=doc.layers[0]?.id;changed();render();$('layout-dialog').close();}
    catch(error){$('layout-status').textContent=error.message;}finally{$('apply-layout').disabled=false;}
  });
  window.addEventListener('beforeunload',event=>{if(dirty||saving||imageBusy){event.preventDefault();event.returnValue='';}});
  document.addEventListener('keydown',event=>{if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='s'){event.preventDefault();save();}});
  render();
})();
