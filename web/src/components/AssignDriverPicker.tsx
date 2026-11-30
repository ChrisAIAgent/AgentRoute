import {useEffect, useId, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {ChevronDown} from 'lucide-react';
import type {PlannedDriver} from '../types';
import {driverColorClass} from '../lib/driverColors';

interface Props {
  drivers: PlannedDriver[];
  value: number | null;
  onChange: (id: number) => void;
}

export default function AssignDriverPicker({drivers, value, onChange}: Props) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState(0);
  const [position, setPosition] = useState<{left: number; width: number; maxHeight: number; top?: number; bottom?: number} | null>(null);
  const selectedIndex = drivers.findIndex(d => d.id === value);
  const selected = drivers[selectedIndex];
  const open = position !== null;

  function show(edge?: 'first' | 'last') {
    const rect = trigger.current!.getBoundingClientRect();
    const width = Math.min(300, window.innerWidth - 16);
    const above = rect.top - 14;
    const below = window.innerHeight - rect.bottom - 14;
    const opensUp = above >= Math.min(300, below);
    setActive(edge === 'first' ? 0 : edge === 'last' ? drivers.length - 1 : Math.max(0, selectedIndex));
    setPosition({
      width,
      left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
      maxHeight: Math.min(300, opensUp ? above : below),
      ...(opensUp ? {bottom: window.innerHeight - rect.top + 6} : {top: rect.bottom + 6}),
    });
  }

  function choose(index: number) {
    if (drivers[index]) onChange(drivers[index].id);
    setPosition(null);
    trigger.current?.focus();
  }

  useEffect(() => {
    if (!open) return;
    list.current?.focus({preventScroll: true});
    const dismiss = (event: PointerEvent) => {
      if (!list.current?.contains(event.target as Node) && !trigger.current?.contains(event.target as Node)) setPosition(null);
    };
    const resize = () => setPosition(null);
    document.addEventListener('pointerdown', dismiss);
    window.addEventListener('resize', resize);
    return () => {
      document.removeEventListener('pointerdown', dismiss);
      window.removeEventListener('resize', resize);
    };
  }, [open]);

  useEffect(() => {
    if (open) list.current?.querySelector('[data-active=true]')?.scrollIntoView({block: 'nearest'});
  }, [active, open]);

  return <>
    <button ref={trigger} type="button" className="assign-driver-trigger" aria-label={selected ? `改派司机，当前 ${selected.name}` : '改派司机'}
      aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? id : undefined} title={selected?.name}
      disabled={!drivers.length}
      onClick={() => open ? setPosition(null) : show()}
      onKeyDown={event => {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        event.preventDefault();
        show(selected ? undefined : event.key === 'ArrowDown' ? 'first' : 'last');
      }}>
      {selected && <span className={`driver-dot ${driverColorClass(selectedIndex)}`} aria-hidden="true"/>}
      <span className="assign-driver-name">{selected?.name ?? '选择司机'}</span>
      <ChevronDown size={13} aria-hidden="true"/>
    </button>
    {position && createPortal(
      <div ref={list} id={id} className="assign-driver-list" role="listbox" aria-label="改派司机" tabIndex={0}
        style={position} aria-activedescendant={drivers[active] ? `${id}-${drivers[active].id}` : undefined}
        onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget) && event.relatedTarget !== trigger.current) setPosition(null);
        }}
        onKeyDown={event => {
          switch (event.key) {
            case 'ArrowDown': setActive(i => Math.min(drivers.length - 1, i + 1)); break;
            case 'ArrowUp': setActive(i => Math.max(0, i - 1)); break;
            case 'Home': setActive(0); break;
            case 'End': setActive(drivers.length - 1); break;
            case 'Enter':
            case ' ': choose(active); break;
            case 'Escape': setPosition(null); trigger.current?.focus(); break;
            case 'Tab': setPosition(null); trigger.current?.focus(); return;
            default: return;
          }
          event.preventDefault();
          event.stopPropagation();
        }}>
        {drivers.map((driver, index) => <div key={driver.id} id={`${id}-${driver.id}`} role="option"
          aria-selected={index === selectedIndex} aria-label={`${driver.name}，${driver.number_of_stops} 站，已分配货量 ${driver.total_load}`}
          data-active={index === active} data-driver-id={driver.id}
          className={`assign-driver-option ${driverColorClass(index)}`}
          onMouseDown={event => event.preventDefault()} onClick={() => choose(index)}>
          <span className="driver-dot" aria-hidden="true"/>
          <span className="assign-driver-name">{driver.name}</span>
          <span className="assign-driver-stops">{driver.number_of_stops} 站</span>
          <span className="assign-driver-load">{driver.total_load}</span>
        </div>)}
      </div>, document.body)}
  </>;
}
