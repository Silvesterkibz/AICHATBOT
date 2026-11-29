// utils.js - small helpers shared by every page.

// Send a request to our server and return the reply.
export async function api(path, options) {
  if (options === undefined) {
    options = {};
  }

  let method = options.method || "GET";
  let headers = {};
  let body = undefined;

  if (options.body) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  let response = await fetch(path, {
    method: method,
    headers: headers,
    body: body,
    credentials: "same-origin"     // send our login cookie
  });

  let data = null;
  try {
    data = await response.json();
  } catch (error) {
    // some replies have no JSON body - that is fine
  }

  if (!response.ok) {
    let message = "Something went wrong. Please try again.";
    if (data && typeof data.detail === "string") {
      message = data.detail;
    } else if (response.status === 422) {
      message = "Please check the form: something is missing or too long.";
    }
    let error = new Error(message);
    error.status = response.status;
    throw error;
  }

  return data;
}

// Make an HTML element. Text is always added as text (never as HTML) - this stops XSS.
export function el(tag, attributes, ...children) {
  let element = document.createElement(tag);

  if (attributes) {
    for (let name in attributes) {
      let value = attributes[name];

      if (value === undefined || value === null || value === false) {
        continue;
      }

      if (name === "class") {
        element.className = value;
      } else if (name.startsWith("on") && typeof value === "function") {
        element.addEventListener(name.slice(2).toLowerCase(), value);
      } else if (value === true) {
        element.setAttribute(name, "");
      } else {
        element.setAttribute(name, value);
      }
    }
  }

  for (let child of children.flat()) {
    if (child === undefined || child === null || child === false) {
      continue;
    }
    if (child instanceof Node) {
      element.append(child);
    } else {
      element.append(document.createTextNode(String(child)));
    }
  }

  return element;
}

// Show a date like "23 Nov 2026, 11:24 am" in the viewer's own time zone.
export function formatDate(isoText) {
  if (!isoText) {
    return "";
  }

  let date = new Date(isoText);
  return date.toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit"
  });
}
