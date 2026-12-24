'use client';
import { useEffect, useRef, useState } from 'react';
import { MapPin } from 'lucide-react';

export type Place = { id?: string | null; name: string; admin1?: string | null; country?: string | null; country_code?: string | null; feature_code?: string | null; latitude: number; longitude: number; timezone?: string | null; source: {label:string;url?:string|null;provenance:string} };
const api = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export default function LocationInput({label,name,placeholder,value,onChange,required}:{label:string;name:string;placeholder:string;value:string;onChange:(value:string,selection:Place|null)=>void;required?:boolean}) {
  const [items,setItems]=useState<Place[]>([]),[open,setOpen]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[active,setActive]=useState(-1);
  const sequence=useRef(0); const timer=useRef<ReturnType<typeof setTimeout>|null>(null); const activeRequest=useRef<AbortController|null>(null);
  useEffect(()=>{const q=value.trim(); if(q.length<2)return;
    const id=++sequence.current; if(timer.current) clearTimeout(timer.current);
    const controller=new AbortController(); activeRequest.current=controller;
    timer.current=setTimeout(async()=>{setBusy(true);setError('');try{const r=await fetch(`${api}/api/providers/suggest?query=${encodeURIComponent(q)}`,{signal:controller.signal});if(!r.ok)throw Error();const result=await r.json();if(id===sequence.current){setItems(result);setOpen(true);setActive(-1);}}catch{if(id===sequence.current&&!controller.signal.aborted){setItems([]);setError('Location suggestions unavailable. You can still enter a full place and country.');setOpen(true);}}finally{if(id===sequence.current)setBusy(false);}},300);
    return()=>{if(timer.current)clearTimeout(timer.current);controller.abort();};
  },[value]);
  function select(place:Place){activeRequest.current?.abort();onChange([place.name,place.admin1,place.country].filter(Boolean).join(', '),place);setItems([]);setOpen(false);}
  return <label className="location-field">{label}<div className="input-wrap"><MapPin size={17} aria-hidden="true"/><input name={name} value={value} placeholder={placeholder} required={required} minLength={2} autoComplete="off" role="combobox" aria-autocomplete="list" aria-expanded={open} aria-controls={`${name}-suggestions`} aria-activedescendant={active>=0?`${name}-option-${active}`:undefined} onChange={e=>{const next=e.target.value;onChange(next,null);if(next.trim().length<2){sequence.current++;activeRequest.current?.abort();setItems([]);setOpen(false);setError('');}}} onFocus={()=>{if(items.length||error)setOpen(true);}} onKeyDown={e=>{if(e.key==='Escape'){sequence.current++;activeRequest.current?.abort();setOpen(false);return;}if(e.key==='ArrowDown'){e.preventDefault();setOpen(true);setActive(i=>Math.min(items.length-1,i+1));}if(e.key==='ArrowUp'){e.preventDefault();setActive(i=>Math.max(0,i-1));}if(e.key==='Enter'&&open&&active>=0&&items[active]){e.preventDefault();select(items[active]);}}}/></div>
    {open&&<div className="location-suggestions" role="listbox" id={`${name}-suggestions`} aria-label={`${label} suggestions`}>{busy&&<div className="suggestion-status" role="status">Finding locations…</div>}{!busy&&error&&<div className="suggestion-status" role="status">{error}</div>}{!busy&&!error&&items.length===0&&<div className="suggestion-status">No matching locations found.</div>}{items.map((place,i)=><button type="button" role="option" aria-selected={active===i} id={`${name}-option-${i}`} key={place.id||`${place.name}-${place.admin1}-${place.country}`} onMouseDown={e=>e.preventDefault()} onClick={()=>select(place)}>{place.name}<small>{[place.admin1,place.country].filter(Boolean).join(', ')}</small></button>)}</div>}
  </label>;
}
