// Transcript timestamps are written by the backend. Calibrate once per
// connection using a fresh session.open acknowledgement, never a saved event.
export class RequestClock {
  private pending?: {id: string; sent: number};
  private offset = 0;

  opening(id: string) {
    this.pending = {id, sent: Date.now()};
  }

  accepted(id: string, timestamp?: string) {
    if (this.pending?.id !== id) return;
    const {sent} = this.pending;
    this.pending = undefined;
    const received = Date.now();
    const server = Date.parse(timestamp ?? '');
    if (!Number.isFinite(server) || received < sent) return;
    this.offset = Math.round(server - (sent + received) / 2);
  }

  now() {
    return Date.now() + this.offset;
  }
}

export const requestClock = new RequestClock();
