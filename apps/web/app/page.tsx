'use client';

import React, { useEffect, useRef, useState } from 'react';

import Link from 'next/link';

import { Activity, ArrowRight, CalendarDays, Check, CircleDollarSign, Compass, Gem, Landmark, Leaf, Menu, Mountain, Palette, Route, Scale, Search, ShieldCheck, Sparkles, Utensils, Wallet, X, CloudSun, Zap } from 'lucide-react';

import { z } from 'zod';

import TripResults, { type PlanData, type TripInput, type StyleOption } from './TripResults';

import LocationInput, { type Place as SelectedPlace } from './LocationInput';

import HeroTravelRoute from './HeroTravelRoute';



 const schema=z.object({origin:z.string().trim().min(2,'Enter a starting city'),destination:z.string().trim().min(2,'Enter a destination'),start:z.string().min(1,'Choose a start date'),end:z.string().min(1,'Choose an end date'),budget:z.coerce.number().positive('Budget must be greater than zero'),travelers:z.coerce.number().int().min(1,'At least one traveller is required').max(20,'Maximum 20 travellers')}).refine(v=>v.origin.toLocaleLowerCase()!==v.destination.toLocaleLowerCase(),{path:['destination'],message:'Choose a destination different from your starting city'}).refine(v=>v.end>=v.start,{path:['end'],message:'End date must follow start date'}).refine(v=>(new Date(v.end).getTime()-new Date(v.start).getTime())<=30*86400000,{path:['end'],message:'Trips are limited to 31 days'});

const api=process.env.NEXT_PUBLIC_API_URL||'http://localhost:8000';

const localDateInputValue=()=>{const now=new Date();const local=new Date(now.getTime()-now.getTimezoneOffset()*60000);return local.toISOString().slice(0,10)};

type Plan=PlanData;

export default function Home(){

 const submitting=useRef(false);

 const budgetSubmitting=useRef(false);

 const [startDate,setStartDate]=useState(''); const [endDate,setEndDate]=useState('');

 const [origin,setOrigin]=useState(''),[destination,setDestination]=useState(''),[originPlace,setOriginPlace]=useState<SelectedPlace|null>(null),[destinationPlace,setDestinationPlace]=useState<SelectedPlace|null>(null),[travelers,setTravelers]=useState(1);

 function changeStartDate(value:string){setStartDate(value);if(!endDate||endDate<value)setEndDate(value)}

 const requestRef=useRef<Record<string, unknown> | null>(null);

 const [menu,setMenu]=useState(false),[busy,setBusy]=useState(false),[message,setMessage]=useState(''),[result,setResult]=useState<Plan|null>(null),[trip,setTrip]=useState<TripInput|null>(null),[comparison,setComparison]=useState<StyleOption[]|null>(null),[compareBusy,setCompareBusy]=useState(false),[lastForm,setLastForm]=useState<HTMLFormElement|null>(null),[replanText,setReplanText]=useState<Record<number,string>>({}),[replanBusy,setReplanBusy]=useState<number|null>(null),[budgetBusy,setBudgetBusy]=useState(false),[progress,setProgress]=useState<{name:string;status:string;detail:string}[]>([]);
 useEffect(()=>{
   try {
     const saved=localStorage.getItem('tripmind:last-trip');
     if(!saved)return;
     const parsed=JSON.parse(saved) as {trip?:TripInput;result?:Plan;request?:Record<string,unknown>};
     if(parsed.trip&&parsed.result?.budget&&Array.isArray(parsed.result.itinerary)){
       // Hydrate the client-only snapshot from browser storage after mount.
       // eslint-disable-next-line react-hooks/set-state-in-effect
       setTrip(parsed.trip);
       setResult(parsed.result);
       requestRef.current=parsed.request||{origin:parsed.trip.origin,destination:parsed.trip.destination,start_date:parsed.trip.start,end_date:parsed.trip.end,budget:parsed.trip.budget,currency:parsed.trip.currency,travelers:parsed.trip.travelers};
     }
   } catch {
     localStorage.removeItem('tripmind:last-trip');
   }
 },[]);
 useEffect(()=>{if(!trip||!result)return;try{localStorage.setItem('tripmind:last-trip',JSON.stringify({trip,result,request:requestRef.current}));}catch{/* Storage can be disabled or full; planning remains usable. */}},[trip,result]);

 async function submit(e:React.FormEvent<HTMLFormElement>){e.preventDefault();if(submitting.current)return;submitting.current=true;setMessage('');setResult(null);setTrip(null);setProgress([]);const f=new FormData(e.currentTarget);const value=schema.safeParse({origin:f.get('origin'),destination:f.get('destination'),start:f.get('start'),end:f.get('end'),budget:f.get('budget'),travelers:f.get('travelers')});if(!value.success){setMessage(value.error.issues[0].message);submitting.current=false;return}const selectedCurrency=String(f.get('currency')||'INR');requestRef.current={origin:value.data.origin,destination:value.data.destination,origin_location:originPlace,destination_location:destinationPlace,start_date:value.data.start,end_date:value.data.end,budget:value.data.budget,currency:selectedCurrency,travelers:value.data.travelers,interests:f.getAll('interests'),transportation:f.get('transportation'),accommodation:f.get('accommodation'),pace:f.get('pace'),style:f.get('style'),dietary_requirements:String(f.get('dietary')||''),accessibility_requirements:String(f.get('accessibility')||'')};setLastForm(e.currentTarget);setBusy(true);try{const response=await fetch(`${api}/api/trips/progress`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(requestRef.current),signal:AbortSignal.timeout(90000)});if(!response.ok){const failure=await response.json().catch(()=>null);throw new Error(typeof failure?.detail==='string'?failure.detail:`Planning service returned HTTP ${response.status}.`)}if(!response.body)throw new Error('Planning stream is unavailable.');const reader=response.body.getReader();const decoder=new TextDecoder();let buffer='';let body:Plan|null=null;while(true){const {value,done}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});const chunks=buffer.split('\n\n');buffer=chunks.pop()||'';for(const chunk of chunks){const event=chunk.match(/^event: (.+)$/m)?.[1];const data=chunk.match(/^data: (.+)$/m)?.[1];if(!data)continue;const parsed=JSON.parse(data);if(event==='agent'&&parsed.agent)setProgress(items=>[...items,parsed.agent]);if(event==='error')throw new Error(parsed.detail||'Planning service could not complete the trip.');if(event==='complete')body=parsed as Plan;}}if(!body||!body.budget||!Array.isArray(body.itinerary))throw new Error('Planning server returned an outdated response. Restart the API and retry.');setResult(body);setTrip({origin:value.data.origin,destination:value.data.destination,start:value.data.start,end:value.data.end,budget:value.data.budget,currency:selectedCurrency,travelers:value.data.travelers,transportation:String(f.get('transportation')||'any')});setComparison(null)}catch(err){setMessage(err instanceof Error?err.message:'Planning service is unavailable.')}finally{setBusy(false);submitting.current=false}}



 async function postPlanAction(path: string, payload: unknown, timeout = 30000) {

   const response = await fetch(api + path, {

     method: 'POST', headers: {'Content-Type': 'application/json'},

     body: JSON.stringify(payload), signal: AbortSignal.timeout(timeout)

   });

   const body = await response.json();

   if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Planning request failed');

   return body;

 }

 async function compareStyles() {

   if (!requestRef.current) return;

   setCompareBusy(true); setMessage('');

   try {

     const body = await postPlanAction('/api/trips/compare-styles', requestRef.current);

     setComparison(body.options);

   } catch (err) { setMessage(err instanceof Error ? err.message : 'Style comparison unavailable.'); }

   finally { setCompareBusy(false); }

 }

 async function applyStyle(style: string) {

   if (!requestRef.current) return;

   const next = {...requestRef.current, style};

   setBusy(true); setMessage('');

   try {

     const body = await postPlanAction('/api/trips/plan', next, 90000);

     requestRef.current = next; setResult(body);

     if (lastForm) (lastForm.elements.namedItem('style') as HTMLSelectElement).value = style;

     setComparison(null);

   } catch (err) { setMessage(err instanceof Error ? err.message : 'Style update unavailable.'); }

   finally { setBusy(false); }

 }

 async function replanDay(day: number) {

   if (!requestRef.current || !result) return;

   const instruction = (replanText[day] || '').trim();

   if (instruction.length < 3) { setMessage('Describe the change in at least three characters.'); return; }

   setReplanBusy(day); setMessage('');

   try {

     const body = await postPlanAction('/api/trips/replan-day', {

       request: requestRef.current, itinerary: result.itinerary,

       attractions: result.attractions, day, instruction

     }, 90000);

     const byId = new Map([...result.attractions, ...(body.attractions || [])].map(place => [place.id || place.name, place]));

     setResult({...result, itinerary: body.itinerary,

       attractions: [...byId.values()],

       packing_checklist: body.packing_checklist || result.packing_checklist,

       weather: body.weather ?? null});

     setReplanText({...replanText, [day]: ''});

   } catch (err) { setMessage(err instanceof Error ? err.message : 'Day regeneration unavailable.'); }

   finally { setReplanBusy(null); }

 }

 async function recalculateBudget(amount: number) {

   if (!requestRef.current || !result || !Number.isFinite(amount) || amount <= 0 || budgetSubmitting.current) return;

   budgetSubmitting.current = true;

   const next = {...requestRef.current, budget: amount};

   setBudgetBusy(true); setMessage('');

   try {

     const body = await postPlanAction('/api/trips/recalculate-budget', next);

     requestRef.current = next;

     setResult({...result, budget: body,

       transportation_options: body.transportation_options || result.transportation_options,

       accommodation_options: body.accommodation_options || result.accommodation_options});

     setTrip(previous => previous ? {...previous, budget: amount} : previous);

     if (lastForm) (lastForm.elements.namedItem('budget') as HTMLInputElement).value = String(amount);

     setComparison(null);

   } catch (err) { setMessage(err instanceof Error ? err.message : 'Budget recalculation unavailable.'); }

   finally { budgetSubmitting.current = false; setBudgetBusy(false); }

 }

 async function recalculateBudgetWithQuotes(amount: number, values: Record<string,string>): Promise<boolean> {

   if (!requestRef.current || !result || !Number.isFinite(amount) || amount <= 0) { setMessage('Enter a valid positive trip budget.'); return false; }

   const expense_quotes: Record<string,number> = {};

   for (const [key, raw] of Object.entries(values)) {

     if (raw.trim() === '') continue;

     const parsed = Number(raw);

     if (!Number.isFinite(parsed) || parsed < 0 || parsed > 1_000_000 || !/^\d+(\.\d{1,2})?$/.test(raw.trim())) { setMessage('Expense quotes must be between 0 and 1,000,000 with up to two decimal places.'); return false; }

     expense_quotes[key] = parsed;

   }

   if (budgetSubmitting.current) return false;

   budgetSubmitting.current = true;

   setBudgetBusy(true); setMessage('');

   const next = {...requestRef.current, budget: amount, expense_quotes};

   try {

     const body = await postPlanAction('/api/trips/recalculate-budget', next);

     requestRef.current = next;

     setResult(current => current ? {...current, budget: body,

       transportation_options: body.transportation_options || current.transportation_options,

       accommodation_options: body.accommodation_options || current.accommodation_options} : current);

     setTrip(current => current ? {...current, budget: amount} : current);

     if (lastForm) (lastForm.elements.namedItem('budget') as HTMLInputElement).value = String(amount);

     setComparison(null);

     return true;

   } catch (err) { setMessage(err instanceof Error ? err.message : 'Budget recalculation unavailable.'); return false; }

   finally { budgetSubmitting.current = false; setBudgetBusy(false); }

 }

 return <main><header className="nav"><Link className="brand" href="/"><span className="brand-mark"><Compass size={22}/></span>TripMind <span className="brand-ai">AI</span></Link><nav className={menu?'nav-links open':'nav-links'} aria-label="Main navigation"><a href="#features" onClick={()=>setMenu(false)}>Features</a><a href="#planner" onClick={()=>setMenu(false)}>Plan a trip</a><a href="#about" onClick={()=>setMenu(false)}>How it works</a></nav><a className="nav-cta" href="#planner">Plan your trip <ArrowRight size={17}/></a><button type="button" aria-label="Toggle navigation" aria-expanded={menu} className="menu-button" onClick={()=>setMenu(!menu)}>{menu?<X/>:<Menu/>}</button></header>

 <section id="home" className="hero"><div className="hero-copy"><div className="eyebrow"><Sparkles size={15}/> YOUR AI TRAVEL WORKSPACE</div><h1>Plan smarter.<br/><span>Travel better.</span></h1><p className="hero-text">Create personalized itineraries, explore destinations, compare travel options and manage your budget with intelligent AI agents.</p><div className="hero-actions"><a className="primary" href="#planner">Plan your trip <ArrowRight size={18}/></a><a className="secondary" href="#features">Explore features</a></div><p className="hero-note"><ShieldCheck size={16}/> Transparent estimates · no booking required</p></div><HeroTravelRoute/></section>

 <section className="feature-section section" id="features"><div className="section-intro"><div className="eyebrow">ONE PLACE FOR THE WHOLE PLAN</div><h2>Everything your trip needs</h2><p>Plan with useful tools and clear sources at every step.</p></div><div className="cards"><article><Sparkles/><h3>AI itinerary planning</h3><p>Build a day by day draft around your dates, interests and pace.</p></article><article><Wallet/><h3>Smart budgeting</h3><p>See category estimates, compare styles and recalculate as plans change.</p></article><article><Search/><h3>Destination research</h3><p>Discover nearby places from sourced destination data.</p></article><article><Route/><h3>Interactive maps</h3><p>Review day routes, road distances and travel times when available.</p></article><article><CloudSun/><h3>Weather intelligence</h3><p>View available forecasts alongside your itinerary.</p></article></div></section>

 <section className="planner section" id="planner"><div className="section-intro"><div className="eyebrow">START PLANNING</div><h2>Build your trip</h2><p>Tell us where you want to go and how you like to travel.</p></div><form className="trip-form" onSubmit={submit}>
 <section className="form-block journey-block" aria-labelledby="journey-heading">
  <h3 className="form-block-heading" id="journey-heading"><Compass size={19}/> Your journey</h3>
  <div className="form-grid">
   <LocationInput label="Leaving from" name="origin" placeholder="e.g. New York" required value={origin} onChange={(value,place)=>{setOrigin(value);setOriginPlace(place)}}/>
   <LocationInput label="Going to" name="destination" placeholder="e.g. Kyoto, Japan" required value={destination} onChange={(value,place)=>{setDestination(value);setDestinationPlace(place)}}/>
   <label>Departing<div className="input-wrap"><CalendarDays size={17}/><input name="start" type="date" min={localDateInputValue()} value={startDate} onChange={event=>changeStartDate(event.target.value)} required/></div></label>
   <label>Returning<div className="input-wrap"><CalendarDays size={17}/><input name="end" type="date" min={startDate||localDateInputValue()} value={endDate} onChange={event=>setEndDate(event.target.value)} required/></div></label>
   <label>Total budget<div className="input-wrap"><Wallet size={17}/><input name="budget" type="number" placeholder="2,500" min="1" required/><select name="currency" aria-label="Currency" defaultValue="INR"><option value="INR">INR (₹)</option><option value="USD">USD ($)</option><option value="EUR">EUR (€)</option><option value="GBP">GBP (£)</option><option value="CAD">CAD (CA$)</option><option value="AUD">AUD (A$)</option><option value="JPY">JPY (¥)</option></select></div></label>
   <label>Travellers<div className="traveller-control"><button type="button" aria-label="Decrease travellers" disabled={travelers<=1} onClick={()=>setTravelers(v=>Math.max(1,v-1))}>−</button><input name="travelers" type="number" min="1" max="20" step="1" value={travelers} required onChange={e=>{const n=e.target.valueAsNumber;if(Number.isInteger(n)&&n>=1&&n<=20)setTravelers(n);else if(e.target.value==='')setTravelers(0);}}/><button type="button" aria-label="Increase travellers" disabled={travelers>=20} onClick={()=>setTravelers(v=>Math.min(20,v+1))}>+</button></div></label>
  </div>
 </section>
 <section className="form-block preference-block" aria-labelledby="preference-heading">
  <h3 className="form-block-heading" id="preference-heading"><Route size={19}/> Travel preferences</h3>
  <div className="form-grid preference-grid">
   <label>Getting around<div className="input-wrap"><select name="transportation"><option value="any">Open to options</option><option value="flight">Flight</option><option value="train">Train</option><option value="bus">Bus</option><option value="car">Car</option></select></div></label>
   <label>Stay style<div className="input-wrap"><select name="accommodation"><option value="any">Suggest a fit</option><option value="hostel">Hostel</option><option value="hotel">Hotel</option><option value="apartment">Apartment</option><option value="resort">Resort</option></select></div></label>
   <fieldset className="choice-group"><legend>Travel pace</legend><div className="choice-grid">
    <label className="choice-card"><input type="radio" name="pace" value="relaxed"/><Leaf className="choice-icon" size={17}/><span><strong>Relaxed</strong><small>More time at each stop</small></span></label>
    <label className="choice-card"><input type="radio" name="pace" value="balanced" defaultChecked/><Activity className="choice-icon" size={17}/><span><strong>Balanced</strong><small>A steady daily rhythm</small></span></label>
    <label className="choice-card"><input type="radio" name="pace" value="active"/><Zap className="choice-icon" size={17}/><span><strong>Active</strong><small>Fit more into each day</small></span></label>
   </div></fieldset>
   <fieldset className="choice-group"><legend>Trip style</legend><div className="choice-grid">
    <label className="choice-card"><input type="radio" name="style" value="economical"/><CircleDollarSign className="choice-icon" size={17}/><span><strong>Economical</strong><small>Keep costs in focus</small></span></label>
    <label className="choice-card"><input type="radio" name="style" value="balanced" defaultChecked/><Scale className="choice-icon" size={17}/><span><strong>Balanced</strong><small>Comfort and value</small></span></label>
    <label className="choice-card"><input type="radio" name="style" value="premium"/><Gem className="choice-icon" size={17}/><span><strong>Premium</strong><small>Prioritize comfort</small></span></label>
   </div></fieldset>
  </div>
 </section>
 <fieldset className="interests"><legend><Sparkles size={17}/> What do you enjoy?</legend>{[{label:'Culture',Icon:Landmark},{label:'Food',Icon:Utensils},{label:'Nature',Icon:Leaf},{label:'History',Icon:Landmark},{label:'Art',Icon:Palette},{label:'Outdoors',Icon:Mountain}].map(({label,Icon})=><label key={label}><input type="checkbox" name="interests" value={label.toLowerCase()}/><span><Icon size={16}/>{label}</span></label>)}</fieldset>
 <button className="primary submit" disabled={busy}>{busy?'Coordinating the planning steps…':'Build my trip'} <ArrowRight size={17}/></button>
</form>{message&&<p className="notice" role="alert">{message}</p>}{busy&&<div className="loading" role="status"><span className="spinner"/><div><strong>Building your trip</strong><div className="progress-list">{progress.length?progress.map((a,i)=><span key={i}><Check size={14}/>{a.name}: {a.status}</span>):<span>Starting the planning workflow…</span>}</div></div></div>}{result&&trip&&<TripResults result={result} trip={trip} comparison={comparison} compareBusy={compareBusy} budgetBusy={budgetBusy} replanBusy={replanBusy} busy={busy} replanText={replanText} setReplanText={setReplanText} recalculateBudget={recalculateBudget} recalculateBudgetWithQuotes={recalculateBudgetWithQuotes} compareStyles={compareStyles} applyStyle={applyStyle} replanDay={replanDay}/>}<p className="form-note"><ShieldCheck size={16}/> Trip details are processed by planning providers. No booking is made.</p></section>

 <section className="approach section" id="about"><div className="approach-head"><div><div className="eyebrow">HOW IT WORKS</div><h2>From idea to itinerary</h2></div><p>TripMind brings destination research, planning, budgets and maps into one workspace.</p></div><div className="steps"><div><span>01</span><strong>Share your plans</strong><p>Enter dates, budget and travel preferences.</p></div><div><span>02</span><strong>Review your draft</strong><p>See the itinerary, sourced places and estimated costs.</p></div><div><span>03</span><strong>Make it yours</strong><p>Compare styles, change a day and recalculate.</p></div></div></section><footer><span>TripMind AI | Developed by Priyam</span></footer></main>;

}
