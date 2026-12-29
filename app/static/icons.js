// Inline line icons use the surrounding text color in both themes.
const paths = {
  mic: "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 10v2a7 7 0 0 0 14 0v-2M12 19v3",
  muted: "M9 5a3 3 0 0 1 6 0v6M9 9v3a3 3 0 0 0 4 3M5 10v2a7 7 0 0 0 12 5M19 13v-3M12 19v3M2 2l20 20",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0zm-2 5 6 6",
  plus: "M12 5v14M5 12h14",
  sparkle: "m10 4 2.1 6L18 12l-5.9 2L10 20l-2-6-6-2 6-2zM19 2v5m-2.5-2.5h5M19 17v4m-2-2h4",
  folder: "M2 7V5a1 1 0 0 1 1-1h6l3 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2zM2 10h20",
  tasks: "M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9m-6 7 3 3 9-10",
  chart: "M4 3v16a1 1 0 0 0 1 1h16M9 15V9m5 6V4m5 11v-4",
  settings: "M10 2h4l.7 2.6 2 .9 2.4-1.2 2 3.5-1.9 2v4.4l1.9 2-2 3.5-2.4-1.2-2 .9L14 22h-4l-.7-2.6-2-.9-2.4 1.2-2-3.5 1.9-2V9.8l-1.9-2 2-3.5 2.4 1.2 2-.9zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0",
  logout: "M10 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h5m-1-8h12m-5-5 5 5-5 5",
  online: "M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM12 18v3m-4 0h8",
  room: "M13 8a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0zM2 20v-1a5 5 0 0 1 5-5h5a5 5 0 0 1 5 5v1M17 5a3.5 3.5 0 0 1 0 6m2 3q3 1 3 6",
  upload: "M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3M12 15V3m-5 5 5-5 5 5",
  wave: "M2 10v4m4-8v12m4-15v18m4-13v8m4-11v14m4-9v4",
  lock: "M7 10V7a5 5 0 0 1 10 0v3M6 10h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2zM12 15v2",
  user: "M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0zM4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  down: "m6 9 6 6 6-6",
  eye: "M2 12Q12-4 22 12 12 28 2 12zM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  hide: "m3 3 18 18M6 7q-2 1-4 5 6 10 15 6M10 5q7-2 12 7l-3 4",
  mark: "M6 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16l-6-4z",
  sliders: "M4 7h5m5 0h6M4 17h8m5 0h3M14 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0zm3 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0z",
  shield: "m12 2 8 3v6q0 7-8 11-8-4-8-11V5zM8.5 12l2.5 2.5 5-5",
  menu: "M3 6h18M3 12h18M3 18h18",
  close: "M5 5l14 14m0-14L5 19",
};
export function icon(name, size = 19) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  for (const [key, value] of Object.entries({ width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": true })) svg.setAttribute(key, value);
  path.setAttribute("d", paths[name]);
  svg.append(path);
  return svg;
}
