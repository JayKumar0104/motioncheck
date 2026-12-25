// Small original stroke symbols, rendered on a 24 px grid.
const strokes = {
 cube:"M12 2 2 7v10l10 5 10-5V7L12 2ZM2 7l10 5 10-5M12 12v10M7 4.5l10 5",
 down:"M6 9l6 6 6-6", close:"M6 6l12 12M6 18 18 6", arrow:"M5 12h14m-6-6 6 6-6 6",
 info:"M22 12a10 10 0 1 0-20 0 10 10 0 1 0 20 0M12 11v6M12 7v.2",
 help:"M22 12a10 10 0 1 0-20 0 10 10 0 1 0 20 0M9 9a3 3 0 1 1 4.2 2.7Q12 12.3 12 14M12 17v.1",
 printer:"M6 8V3h12v5M6 17H2V8h20v9h-4M6 14h12v7H6zM18 11h.5",
 folder:"M3 19 6 9h16l-3 10H3L2 5h7l2 2h8v2",download:"M12 3v12M6 10l6 6 6-6M3 16v5h18v-5",
 scan:"M3 8V3h5m8 0h5v5m0 8v5h-5M8 21H3v-5M12 7l5 5-5 5-5-5z",
 layers:"M12 3 2 8l10 5 10-5zM2 12l10 5 10-5M2 16l10 5 10-5",
 overhang:"M3 21V4h18v5H9v12zM14 13v6m-3-3 3 3 3-3M20 13v1",
 plate:"M2 16l10 5 10-5-5-3M7 13l-5 3M6 7l6-3 6 3v6l-6 3-6-3zM6 7l6 3 6-3m-6 3v6",
 fit:"M3 9V3h6M15 3h6v6M21 15v6h-6M9 21H3v-6M9 12h6M12 9v6",
 cut:"M2 15 9 5h13l-7 10zM7 4v3m10 6v7M4 19h16M12 2v20",
 ruler:"M3 16 16 3l5 5L8 21zM7 12l3 3M10 9l2 2m1-5 3 3",
 star:"M12 2 15 9 22 9 16.5 14 18.5 21 12 17 5.5 21 7.5 14 2 9 9 9z",
 edges:"M12 3 3 8v9l9 5 9-5V8zM3 8l9 5 9-5M12 13v9M3 17l9-4 9 4M12 3v10",
 grid:"M3 3h18v18H3zM9 3v18M15 3v18M3 9h18M3 15h18",
 rotate:"M3 9a9 9 0 1 1 0 6M3 3v6h6M8 14l4-2 4 2-4 2-4-2z",
 tune:"M3 7h5m4 0h9M3 17h9m4 0h5M8 4h4v6H8zm4 10h4v6h-4z",
 split:"M3 4h18v16H3zM12 4v16M6 12h3m6 0h3",
 reverse:"M4 8h16l-4-4M20 16H4l4 4", check:"M4 13l5 5L20 6",
 warning:"M12 3 2 21h20zM12 9v5m0 3v.1",
 violation:"M8 2h8l6 6v8l-6 6H8l-6-6V8zM8 8l8 8m0-8-8 8",
 target:"M20 12a8 8 0 1 0-16 0 8 8 0 1 0 16 0M12 2v5m0 10v5M2 12h5m10 0h5",
};
export const ico = k=>'<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="'+strokes[k]+'"/></svg>';
document.querySelectorAll("[data-icon]").forEach(e=>{e.innerHTML=ico(e.dataset.icon);if(e.title)e.setAttribute("aria-label",e.title)});
