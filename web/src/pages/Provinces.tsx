import { useState } from 'react';
import './provinces.css';
import { GeoProvince } from '../types';
import ViewState from '../components/ViewState';

export default function Provinces({provinces,onOpenCity}:{provinces?:GeoProvince[];onOpenCity:(code:string)=>void}) {
  const [expanded,setExpanded]=useState<string|null>(null);
  if(provinces===undefined) return <ViewState kind="loading">加载省份…</ViewState>;
  if(!provinces.length) return <ViewState kind="empty" hint="省份注册表为空，请刷新后重试。">暂无省份</ViewState>;
  return <section className="province-pick">
    <header className="province-pick-head">
      <h1>选择省份 <span className="province-pick-en">Select a province</span></h1>
      <p>进入城市工作区，管理该城市的分单项目。</p>
    </header>
    <div className="province-grid">
      {provinces.map(p=>{
        const open=expanded===p.code;
        return <article key={p.code} className={`province-card${open?' open':''}${p.cities.length?' has-cities':''}`}>
          <button className="province-card-head" aria-expanded={open} onClick={()=>setExpanded(open?null:p.code)}>
            <span className="province-art">
              <img src={`/provinces/${p.code}.jpg`} alt="" loading="lazy" onError={event=>{event.currentTarget.style.visibility='hidden';}}/>
              <span className="province-chip">{p.cities.length?`${p.cities.length} 城市`:'即将开通'}</span>
            </span>
            <span className="province-names"><strong>{p.name_zh}</strong><em>{p.name_en}</em></span>
          </button>
          {open&&<div className="province-cities">
            {p.cities.length
              ? p.cities.map(c=><button key={c.code} className="city-pick" onClick={()=>onOpenCity(c.code)}>
                  <span className="city-pick-names"><strong>{c.name_zh}</strong><em>{c.name_en}</em></span>
                  <span className="city-enter">进入 →</span>
                </button>)
              : <p className="province-empty">暂无开通城市 <em>No cities yet</em></p>}
          </div>}
        </article>;
      })}
    </div>
  </section>;
}
