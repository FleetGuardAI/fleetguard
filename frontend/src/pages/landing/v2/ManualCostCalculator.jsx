import React, { useState } from 'react';
import { Info } from 'lucide-react';
import { RevealOnScroll } from '@/components/ui/RevealOnScroll';

function SliderField({ id, label, value, min, max, onChange, suffix }) {
  const pct = ((value - min) / (max - min)) * 100;

  return (
    <div>
      <div className="flex items-center justify-between gap-2 mb-2">
        <label htmlFor={id} className="text-[13px] font-medium text-[#525860]">
          {label}
        </label>
        <span className="font-tabular-mono text-[13px] font-semibold text-[#1C1F22]">
          {value.toLocaleString('en-IN')}{' '}
          <span className="font-v2 font-normal text-[#6E747C]">{suffix}</span>
        </span>
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        style={{
          background: `linear-gradient(to right, #1C1F22 0%, #1C1F22 ${pct}%, #ECEAE4 ${pct}%, #ECEAE4 100%)`,
        }}
        className="v2-graphite-range"
      />
    </div>
  );
}

export function ManualCostCalculator() {
  const [fleetSize, setFleetSize] = useState(50);
  const [tripsPerMonth, setTripsPerMonth] = useState(400);
  const [peopleManaging, setPeopleManaging] = useState(3);
  const [hoursPerDay, setHoursPerDay] = useState(6);

  const workingDaysPerMonth = 26;
  const avgHourlyCost = 300;

  const baseStaffHours = peopleManaging * hoursPerDay * workingDaysPerMonth;
  const scaleMultiplier = 1 + fleetSize / 200 + tripsPerMonth / 1000;
  const totalHoursPerMonth = Math.round(baseStaffHours * scaleMultiplier);
  const totalCostPerMonth = totalHoursPerMonth * avgHourlyCost;

  return (
    <section
      id="calculator"
      className="bg-[#ECEAE4] border-y border-[#DFDCD4] py-16 sm:py-20 font-v2"
    >
      <div className="mx-auto max-w-[1200px] px-4 sm:px-6 lg:px-8">
        <RevealOnScroll>
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
            {/* Left Copy (3 cols) */}
            <div className="lg:col-span-3 space-y-3">
              <div className="flex items-center gap-2">
                <span className="h-[2px] w-6 bg-[#1C1F22]" />
                <span className="text-[12px] font-medium text-[#525860]">The hidden cost</span>
              </div>

              <h2 className="text-[28px] sm:text-[32px] font-semibold leading-[1.15] tracking-[-0.02em] text-[#1C1F22]">
                Manual fleet management is expensive.
              </h2>

              <p className="text-[14px] leading-[1.6] text-[#525860]">
                Your team spends hours collecting receipts, checking bills, and chasing drivers—while fuel leaks quietly slip through.
              </p>
            </div>

            {/* Center White Card with 4 Sliders (5 cols) */}
            <div className="lg:col-span-5 rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-6 sm:p-7 shadow-v2-card transition-all duration-200 hover:shadow-md">
              <h3 className="text-[15px] font-semibold text-[#1C1F22] mb-6">
                Calculate your manual operations cost
              </h3>

              <div className="space-y-5">
                <SliderField
                  id="calc-fleet-size"
                  label="Fleet size"
                  value={fleetSize}
                  min={10}
                  max={500}
                  onChange={setFleetSize}
                  suffix="trucks"
                />
                <SliderField
                  id="calc-trips-month"
                  label="Trips per month"
                  value={tripsPerMonth}
                  min={50}
                  max={2000}
                  onChange={setTripsPerMonth}
                  suffix="trips"
                />
                <SliderField
                  id="calc-people"
                  label="People managing"
                  value={peopleManaging}
                  min={1}
                  max={20}
                  onChange={setPeopleManaging}
                  suffix="people"
                />
                <SliderField
                  id="calc-hours"
                  label="Hours per day"
                  value={hoursPerDay}
                  min={1}
                  max={12}
                  onChange={setHoursPerDay}
                  suffix="hours"
                />
              </div>
            </div>

            {/* Right Matte #1C1F22 Output Card + White Insight Card (4 cols) */}
            <div className="lg:col-span-4 space-y-4">
              <div className="rounded-[8px] border border-white/10 bg-[#1C1F22] p-6 text-[#F5F4F0] shadow-v2-frame">
                <div className="text-[12px] font-medium text-[#A8ADB5]">
                  Estimated manual cost
                </div>

                <div className="mt-3 font-tabular-mono text-[22px] sm:text-[24px] font-semibold text-[#F5F4F0]">
                  ~{totalHoursPerMonth.toLocaleString('en-IN')} hours/month
                </div>

                <div className="mt-1.5 flex items-center gap-2">
                  <span className="font-tabular-mono text-[22px] sm:text-[24px] font-semibold text-[#D9A11B]">
                    = ₹{totalCostPerMonth.toLocaleString('en-IN')} / month
                  </span>
                  <div className="group relative">
                    <Info
                      className="h-4 w-4 text-[#A8ADB5] hover:text-[#F5F4F0] cursor-pointer"
                      aria-label="Calculation note"
                    />
                    <div className="pointer-events-none absolute bottom-full right-0 mb-2 w-52 rounded-[6px] border border-[#E5E2DA] bg-white p-2.5 text-[11px] leading-[1.45] text-[#1C1F22] opacity-0 shadow-v2-card transition-opacity group-hover:opacity-100 z-20">
                      Calculated using an illustrative estimate of ₹{avgHourlyCost}/hour for administrative staff.
                    </div>
                  </div>
                </div>

                <p className="mt-4 pt-3 border-t border-white/[0.1] text-[12px] leading-[1.55] text-[#A8ADB5]">
                  Time spent coordinating trips, checking Lorry Receipt (LR) paperwork, and following up with drivers—before counting diesel variance.
                </p>
              </div>

              <div className="rounded-[8px] border border-[#E5E2DA] bg-[#FFFFFF] p-4 shadow-v2-card">
                <p className="text-[13px] font-medium leading-[1.5] text-[#1C1F22]">
                  That is{' '}
                  <span className="font-tabular-mono font-semibold text-[#2B4C7E]">
                    {totalHoursPerMonth.toLocaleString('en-IN')}
                  </span>{' '}
                  hours that could be spent growing the business.
                </p>
              </div>
            </div>
          </div>
        </RevealOnScroll>
      </div>
    </section>
  );
}
