import {useEffect,useRef,useState} from 'react';

export function useHorizontalViewport(){
  const ref=useRef<HTMLDivElement>(null);
  const [viewport,setViewport]=useState({left:0,width:1000});
  useEffect(()=>{
    const el=ref.current;if(!el)return;let frame=0;
    const update=()=>{frame=0;const left=el.scrollLeft,width=el.clientWidth;
      // Height-only changes (lasso collapse) must not re-render the track: the scale depends on width alone.
      setViewport(previous=>previous.left===left&&previous.width===width?previous:{left,width});};
    const scroll=()=>{if(!frame)frame=requestAnimationFrame(update);};
    const observer=new ResizeObserver(scroll);observer.observe(el);el.addEventListener('scroll',scroll,{passive:true});update();
    return()=>{observer.disconnect();el.removeEventListener('scroll',scroll);cancelAnimationFrame(frame);};
  },[]);
  return {ref,...viewport};
}
