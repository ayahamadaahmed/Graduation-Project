// Weekly availability rules for MedMind doctors.
// days: 0=Sun..6=Sat. kind: 'work' (bookable slots) or 'break'.

const doctorIds = [
  'd1', 'd2', 'd3', 'd4', 'd5', 'd6', 'd7', 'd8',
  'd9', 'd10', 'd11', 'd12', 'd13', 'd14', 'd15', 'd16'
]

const mk = d => [
  {
    id: `AV-${d}-1`,
    doctorId: d,
    kind: 'work',
    days: [0, 1, 2, 3, 4], // Sun-Thu
    start: '09:00',
    end: '13:00',
    duration: 30,
    enabled: true
  },
  {
    id: `AV-${d}-2`,
    doctorId: d,
    kind: 'work',
    days: [0, 1, 2, 3, 4], // Sun-Thu
    start: '16:00',
    end: '20:00',
    duration: 30,
    enabled: true
  }
]

export const seedAvailability = [
  ...doctorIds.flatMap(mk),
  {
    id: 'AV-d1-b',
    doctorId: 'd1',
    kind: 'break',
    days: [0, 1, 2, 3, 4],
    start: '11:30',
    end: '12:00',
    duration: 30,
    enabled: true
  },
  {
    id: 'AV-d3-b',
    doctorId: 'd3',
    kind: 'break',
    days: [0, 1, 2, 3, 4],
    start: '18:00',
    end: '18:30',
    duration: 30,
    enabled: true
  }
]
