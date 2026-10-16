"use client";
import {ChevronLeft, ChevronRight} from "lucide-react";
import {useMonthName} from "@/i18n/months";

export function PickerNavigation({year, month, onYear, onMonth, previous, next, previousDisabled, nextDisabled, labels}: {
  year: number; month?: number; onYear: (year: number) => void; onMonth?: (month: number) => void;
  previous: () => void; next: () => void; previousDisabled: boolean; nextDisabled: boolean;
  labels: {year: string; month?: string; previous: string; next: string};
}) {
  const monthName = useMonthName();
  return <div className="picker-navigation"><button type="button" className="icon-button" aria-label={labels.previous} disabled={previousDisabled} onClick={previous}><ChevronLeft size={17}/></button><div className="picker-navigation-fields"><input aria-label={labels.year} type="number" min={2000} max={2200} value={year} onChange={event => {const value=Number(event.target.value); if(Number.isInteger(value) && value>=2000 && value<=2200) onYear(value);}}/>{month !== undefined && <select aria-label={labels.month} value={month} onChange={event => onMonth?.(Number(event.target.value))}>{Array.from({length:12},(_,index)=><option key={index} value={index+1}>{monthName(index+1,"short")}</option>)}</select>}</div><button type="button" className="icon-button" aria-label={labels.next} disabled={nextDisabled} onClick={next}><ChevronRight size={17}/></button></div>;
}
