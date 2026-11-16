/* Minimal MP4 demuxer for the base videos (one H.264 video track + one AAC audio track). */
function demuxMP4(buf){
  const dv=new DataView(buf), u8=new Uint8Array(buf);
  const str=o=>String.fromCharCode(u8[o],u8[o+1],u8[o+2],u8[o+3]);
  function boxes(start,end){ const out=[]; let o=start;
    while(o+8<=end){ let size=dv.getUint32(o), hdr=8; const type=str(o+4);
      if(size===1){ size=Number(dv.getBigUint64(o+8)); hdr=16; } else if(size===0) size=end-o;
      if(size<8) break; out.push({type,data:o+hdr,end:o+size}); o+=size; }
    return out; }
  const find=(l,t)=>l.find(b=>b.type===t), kids=b=>boxes(b.data,b.end);
  function esdsASC(start){ let o=start;
    const rd=()=>{ const tag=u8[o++]; let len=0,b; do{ b=u8[o++]; len=(len<<7)|(b&127); }while(b&128); return {tag,len}; };
    rd(); o+=2; const fl=u8[o++]; if(fl&128) o+=2; if(fl&64) o+=1+u8[o]; if(fl&32) o+=2;
    rd(); o+=13; const d=rd(); return u8.slice(o,o+d.len); }
  const moov=find(boxes(0,buf.byteLength),'moov'); if(!moov) throw new Error('no moov');
  const out={};
  for(const trak of kids(moov).filter(b=>b.type==='trak')){
    const mk=kids(find(kids(trak),'mdia'));
    const mdhd=find(mk,'mdhd'), v1=u8[mdhd.data]===1, timescale=dv.getUint32(mdhd.data+(v1?20:12));
    const htype=str(find(mk,'hdlr').data+8);
    const sk=kids(find(kids(find(mk,'minf')),'stbl'));
    const stsd=find(sk,'stsd'), entry=boxes(stsd.data+8,stsd.end)[0];
    const t={timescale};
    if(htype==='vide'){ t.width=dv.getUint16(entry.data+24); t.height=dv.getUint16(entry.data+26);
      const avcC=find(boxes(entry.data+78,entry.end),'avcC'); t.description=u8.slice(avcC.data,avcC.end);
      t.codec='avc1.'+[1,2,3].map(i=>t.description[i].toString(16).padStart(2,'0')).join(''); }
    else if(htype==='soun'){ t.channels=dv.getUint16(entry.data+16); t.sampleRate=dv.getUint32(entry.data+24)>>>16;
      const esds=find(boxes(entry.data+28,entry.end),'esds'); t.description=esdsASC(esds.data+4); t.codec='mp4a.40.2'; }
    else continue;
    const stsz=find(sk,'stsz'), fixed=dv.getUint32(stsz.data+4), n=dv.getUint32(stsz.data+8);
    const sizes=new Uint32Array(n); for(let i=0;i<n;i++) sizes[i]=fixed||dv.getUint32(stsz.data+12+i*4);
    const stco=find(sk,'stco')||find(sk,'co64'), nc=dv.getUint32(stco.data+4), co=new Array(nc);
    for(let i=0;i<nc;i++) co[i]=stco.type==='stco'?dv.getUint32(stco.data+8+i*4):Number(dv.getBigUint64(stco.data+8+i*8));
    const stsc=find(sk,'stsc'), ns=dv.getUint32(stsc.data+4), sc=[];
    for(let i=0;i<ns;i++){ const o=stsc.data+8+i*12; sc.push([dv.getUint32(o),dv.getUint32(o+4)]); }
    const offs=new Float64Array(n); let s=0, k=0;
    for(let c=0;c<nc&&s<n;c++){ while(k+1<sc.length && c+1>=sc[k+1][0]) k++; let o=co[c];
      for(let j=0;j<sc[k][1]&&s<n;j++){ offs[s]=o; o+=sizes[s]; s++; } }
    const stts=find(sk,'stts'), dts=new Float64Array(n), dur=new Float64Array(n); let i=0, acc=0;
    for(let e=0,ne=dv.getUint32(stts.data+4);e<ne;e++){ const c=dv.getUint32(stts.data+8+e*8), d=dv.getUint32(stts.data+12+e*8);
      for(let j=0;j<c&&i<n;j++,i++){ dts[i]=acc; dur[i]=d; acc+=d; } }
    const cts=Float64Array.from(dts), ctts=find(sk,'ctts');
    if(ctts){ const sv=u8[ctts.data]===1; let q=0;
      for(let e=0,ne=dv.getUint32(ctts.data+4);e<ne;e++){ const c=dv.getUint32(ctts.data+8+e*8), off=sv?dv.getInt32(ctts.data+12+e*8):dv.getUint32(ctts.data+12+e*8);
        for(let j=0;j<c&&q<n;j++,q++) cts[q]+=off; } }
    let key=null; const stss=find(sk,'stss');
    if(stss){ key=new Uint8Array(n); for(let e=0,ne=dv.getUint32(stss.data+4);e<ne;e++) key[dv.getUint32(stss.data+8+e*4)-1]=1; }
    t.samples=Array.from({length:n},(_,j)=>({offset:offs[j],size:sizes[j],dts:dts[j],cts:cts[j],dur:dur[j],key:key?!!key[j]:true}));
    out[htype==='vide'?'video':'audio']=t;
  }
  return out;
}
if (typeof module!=='undefined') module.exports={demuxMP4};
