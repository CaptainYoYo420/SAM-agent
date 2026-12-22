/**
 * Format duration in seconds, switching to dot-minute notation once >= 60s
 * (e.g., 45 -> "45s", 75 -> "1.15 min", 120 -> "2 mins", 146 -> "2.26 mins").
 */
export function formatWorkingDuration(sec?: number): string {
  if (sec === undefined || sec === null || Number.isNaN(sec) || sec <= 0) {
    return '0s'
  }
  if (sec < 1) {
    return `${Math.round(sec * 1000)}ms`
  }
  const totalSec = Math.round(sec)
  if (totalSec < 60) {
    return `${totalSec}s`
  }
  const mins = Math.floor(totalSec / 60)
  const remSec = totalSec % 60
  const unit = mins === 1 ? 'min' : 'mins'
  if (remSec === 0) {
    return `${mins} ${unit}`
  }
  return `${mins}.${String(remSec).padStart(2, '0')} ${unit}`
}
