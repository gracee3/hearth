"use strict";
const byId = id => document.getElementById(id);
let selected = null;
let pending = false;
let refreshing = false;
let lastServiceMessage = "";

function message(text, error = false) {
  byId("message").textContent = text;
  byId("message").classList.toggle("error", error);
}

async function api(path, body) {
  const options = {cache: "no-store", credentials: "same-origin"};
  if (body !== undefined) {
    options.method = "POST";
    options.headers = {"Content-Type": "application/json", "X-Hearth-Request": "1"};
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}

function updatePassword() {
  const secured = byId("security").value !== "open";
  byId("password-field").hidden = !secured;
  byId("password").required = secured;
}

async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const data = await api("/api/status");
    const connected = data.state === "COMPLETED";
    byId("state").textContent = !data.adapter_present ? "Alfa not detected" : data.connecting ? "Connecting…" : connected ? "Wi-Fi connected" : "Not connected";
    byId("connection").textContent = connected ? `${data.ssid} · internet unverified` : data.adapter_present ? "Ready to choose an upstream network" : "Check the Alfa USB connection";
    byId("address").textContent = data.addresses.length ? `IPv4: ${data.addresses.join(", ")}` : "";
    byId("disconnect").disabled = !connected || data.connecting;
    byId("scan").disabled = !data.adapter_present || data.connecting || pending;
    byId("connect").disabled = !data.adapter_present || data.connecting || pending;
    byId("security").querySelector('[value="wpa3"]').disabled = !data.wpa3_supported;
    if (data.message && !pending && data.message !== lastServiceMessage) {
      lastServiceMessage = data.message;
      message(data.message, data.message.startsWith("Connection did not") || data.message.startsWith("Wi-Fi control was lost"));
    }
  } catch (error) {
    byId("state").textContent = "Status unavailable";
    message(error.message, true);
  } finally { refreshing = false; }
}

byId("scan").addEventListener("click", async () => {
  pending = true;
  byId("scan").disabled = true;
  byId("connect").disabled = true;
  message("Scanning nearby networks…");
  try {
    const data = await api("/api/wifi/scan", {});
    const list = byId("networks");
    list.replaceChildren();
    for (const network of data.networks) {
      const row = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "network-choice";
      button.disabled = network.modes.length === 0;
      const name = document.createElement("strong");
      name.textContent = network.ssid;
      const details = document.createElement("span");
      const security = network.modes.map(mode => ({wpa2: "WPA2", wpa3: "WPA3", open: "Open"})[mode]).join(" / ") || "Unsupported security";
      details.textContent = `${security} · ${network.signal} dBm · ${network.frequency >= 5925 ? "6" : network.frequency >= 4900 ? "5" : "2.4"} GHz`;
      button.append(name, details);
      button.addEventListener("click", () => {
        selected = network;
        byId("ssid").value = network.ssid;
        const wpa3Available = !byId("security").querySelector('[value="wpa3"]').disabled;
        byId("security").value = network.modes.includes("wpa3") && wpa3Available ? "wpa3" : network.modes.includes("wpa2") ? "wpa2" : network.modes.includes("open") ? "open" : "wpa3";
        byId("password").value = "";
        updatePassword();
        byId("connect-form").scrollIntoView({behavior: "smooth", block: "center"});
        if (byId("security").value !== "open") byId("password").focus();
        message(`Selected ${network.ssid}.`);
      });
      row.append(button);
      list.append(row);
    }
    if (!data.networks.length) {
      const empty = document.createElement("li");
      empty.className = "empty";
      empty.textContent = "No named networks found. Try again, or enter a hidden SSID below.";
      list.append(empty);
    }
    message(`Found ${data.networks.length} networks.`);
  } catch (error) { message(error.message, true); }
  finally { pending = false; await refresh(); }
});

byId("ssid").addEventListener("input", () => { selected = null; });
byId("security").addEventListener("change", updatePassword);
byId("show-password").addEventListener("click", () => {
  const visible = byId("password").type === "password";
  byId("password").type = visible ? "text" : "password";
  byId("show-password").textContent = visible ? "Hide" : "Show";
  byId("show-password").setAttribute("aria-pressed", String(visible));
});
byId("connect-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (pending) return;
  const bytes = new TextEncoder().encode(byId("ssid").value);
  const hex = selected ? selected.ssid_hex : Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
  pending = true;
  byId("connect").disabled = true;
  try {
    await api("/api/wifi/connect", {ssid_hex: hex, mode: byId("security").value, password: byId("password").value});
    byId("password").value = "";
    message("Connecting through the Alfa…");
  } catch (error) { message(error.message, true); }
  finally { pending = false; await refresh(); }
});
byId("disconnect").addEventListener("click", async () => {
  try { await api("/api/wifi/disconnect", {}); await refresh(); }
  catch (error) { message(error.message, true); }
});
updatePassword();
refresh();
setInterval(refresh, 5000);
