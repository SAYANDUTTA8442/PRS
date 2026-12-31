// Mirrors CLASS_BERTH_TYPES in backend/app/schemas.py
const SLEEPER = 'LB,MB,UB,LB,MB,UB,SL,SU'
const SEATED = Array(12).fill('SEAT').join(',')
export const DEFAULT_LAYOUTS: Record<string, string> = {
  SL: SLEEPER, '3A': SLEEPER, '3E': SLEEPER,
  '2A': 'LB,UB,LB,UB,SL,SU', '1A': 'LB,UB,LB,UB',
  CC: SEATED, EC: SEATED, '2S': SEATED,
}
export const COACH_CLASSES = Object.keys(DEFAULT_LAYOUTS)
