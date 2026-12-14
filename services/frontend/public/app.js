const $ = (id) => document.getElementById(id);
let code = null;

fetch("/api/version").then((r) => r.json()).then((d) => ($("version").textContent = d.version)).catch(() => {});

$("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("error").hidden = true;
  const resp = await fetch("/api/links", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url: $("url").value }),
  });
  const body = await resp.json();
  if (!resp.ok) {
    $("error").textContent = body.detail || "Something went wrong";
    $("error").hidden = false;
    return;
  }
  code = body.code;
  const shortUrl = `${location.origin}/r/${code}`;
  $("short").href = shortUrl;
  $("short").textContent = shortUrl;
  $("count").textContent = "";
  $("result").hidden = false;
});

$("stats").addEventListener("click", async () => {
  const d = await (await fetch(`/api/links/${code}`)).json();
  $("count").textContent = `${d.clicks} click(s)`;
});
