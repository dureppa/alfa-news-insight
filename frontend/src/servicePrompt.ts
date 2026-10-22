/** Сколько разных разборов уже открыто, когда пора просить оценку сервиса. */
export function serviceMilestone(viewed: number): number | null {
  let reached: number | null = null;
  for (const step of [5, 10, 20, 30]) {
    if (viewed >= step) reached = step;
  }
  if (viewed >= 40) reached = Math.floor(viewed / 10) * 10;
  return reached;
}
