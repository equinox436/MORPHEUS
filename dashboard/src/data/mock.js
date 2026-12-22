export const weather = { temp: 26, icon: "⛅", label: "Partly cloudy" };

export const systemStats = [
  { label: "CPU", value: 45 },
  { label: "GPU", value: 67 },
  { label: "RAM", value: 52 },
  { label: "Storage", value: 78 },
];

export const aiConfig = [
  { label: "Engine", value: "Qwen3-VL 4B · Ollama" },
  { label: "Language", value: "English" },
  { label: "Voice", value: "Morpheus" },
  { label: "Recognition", value: "Active" },
  { label: "Mode", value: "Local · Offline" },
];

export const conversation = [
  {
    from: "MORPHEUS",
    text: "Good evening. All systems are online — what shall I do?",
  },
  {
    from: "You",
    text: "Open Notepad and write: my name is claud",
  },
  {
    from: "MORPHEUS",
    text: 'Notepad opened. Text written: "my name is claud". Done.',
  },
];

export const replies = [
  "Processing… done.",
  "Command received — executing now.",
  "Understood. All systems nominal.",
  "On it.",
];

export const events = [
  { time: "09:00", title: "Team Meeting", color: "#ff5f6d" },
  { time: "12:30", title: "Lunch Break", color: "#ffc371" },
  { time: "15:00", title: "Project Review", color: "#00e5ff" },
  { time: "18:30", title: "Gym Session", color: "#a29bfe" },
];

export const reminders = [
  { id: 1, text: "Review dashboard layout", done: false },
  { id: 2, text: "Call with client", done: true },
  { id: 3, text: "Push morpheus-rebrand branch", done: false },
];
