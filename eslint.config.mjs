// Catches what a browser would only find when someone taps the button: names that don't exist, or aren't used.
const browser = ["Blob", "CSS", "Event", "File", "FormData", "Image", "Intl", "Response", "URL", "URLSearchParams", "createImageBitmap",
  "clearInterval", "clearTimeout", "console", "document", "fetch", "getComputedStyle", "history", "innerWidth", "localStorage", "location",
  "navigator", "ResizeObserver", "setInterval", "setTimeout", "window"];
export default [
  { ignores: ["app/static/leaflet/**"] },
  { files: ["app/static/*.js"],
    languageOptions: { ecmaVersion: 2024, sourceType: "module", globals: Object.fromEntries(browser.map(name => [name, "readonly"])) },
    rules: { "no-undef": "error", "no-unused-vars": ["error", { args: "after-used" }], "no-dupe-keys": "error", "no-redeclare": "error",
      "no-import-assign": "error", "no-const-assign": "error", "no-shadow": "error", "no-unreachable": "error" } },
];
