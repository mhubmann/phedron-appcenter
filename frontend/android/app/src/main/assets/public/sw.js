/**
 * Copyright 2018 Google Inc. All Rights Reserved.
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *     http://www.apache.org/licenses/LICENSE-2.0
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

// If the loader is already loaded, just stop.
if (!self.define) {
  let registry = {};

  // Used for `eval` and `importScripts` where we can't get script URL by other means.
  // In both cases, it's safe to use a global var because those functions are synchronous.
  let nextDefineUri;

  const singleRequire = (uri, parentUri) => {
    uri = new URL(uri + ".js", parentUri).href;
    return registry[uri] || (
      
        new Promise(resolve => {
          if ("document" in self) {
            const script = document.createElement("script");
            script.src = uri;
            script.onload = resolve;
            document.head.appendChild(script);
          } else {
            nextDefineUri = uri;
            importScripts(uri);
            resolve();
          }
        })
      
      .then(() => {
        let promise = registry[uri];
        if (!promise) {
          throw new Error(`Module ${uri} didn’t register its module`);
        }
        return promise;
      })
    );
  };

  self.define = (depsNames, factory) => {
    const uri = nextDefineUri || ("document" in self ? document.currentScript.src : "") || location.href;
    if (registry[uri]) {
      // Module is already loading or loaded.
      return;
    }
    let exports = {};
    const require = depUri => singleRequire(depUri, uri);
    const specialDeps = {
      module: { uri },
      exports,
      require
    };
    registry[uri] = Promise.all(depsNames.map(
      depName => specialDeps[depName] || require(depName)
    )).then(deps => {
      factory(...deps);
      return exports;
    });
  };
}
define(['./workbox-afac4cd2'], (function (workbox) { 'use strict';

  self.skipWaiting();
  workbox.clientsClaim();
  /**
   * The precacheAndRoute() method efficiently caches and responds to
   * requests for URLs in the manifest.
   * See https://goo.gl/S9QRab
   */
  workbox.precacheAndRoute([{
    "url": "pwa-maskable-512x512.png",
    "revision": "f313e541bf8f50e505fa9879b5d8e298"
  }, {
    "url": "pwa-512x512.png",
    "revision": "c06a68466754b04f45ac29c9a297dff2"
  }, {
    "url": "pwa-192x192.png",
    "revision": "521040429445eb94f4b1be3a6a1c39ce"
  }, {
    "url": "index.html",
    "revision": "534698d3128794f4518d6f92a90b9043"
  }, {
    "url": "icon.svg",
    "revision": "9a7f1e1e3339dd453338bff4f9beb6ed"
  }, {
    "url": "favicon.ico",
    "revision": "c28f12a3545dd05a2df516889add0a66"
  }, {
    "url": "env-config.js",
    "revision": "f79d70f137de2cb950c0a3a6ae7c1397"
  }, {
    "url": "apple-touch-icon.png",
    "revision": "d6bf1e309282ca9120bbaace9064b182"
  }, {
    "url": "assets/workbox-window.prod.es5-Bd17z0YL.js",
    "revision": null
  }, {
    "url": "assets/web-aDYrmpB4.js",
    "revision": null
  }, {
    "url": "assets/web-B0WWP0jd.js",
    "revision": null
  }, {
    "url": "assets/index-C3pHHMgY.css",
    "revision": null
  }, {
    "url": "assets/index-Bw58gclg.js",
    "revision": null
  }, {
    "url": "assets/aistudio/edit-the-logo--remove-the-white--phedron--wordmark_25974390.png",
    "revision": null
  }, {
    "url": "apple-touch-icon.png",
    "revision": "d6bf1e309282ca9120bbaace9064b182"
  }, {
    "url": "favicon.ico",
    "revision": "c28f12a3545dd05a2df516889add0a66"
  }, {
    "url": "icon.svg",
    "revision": "9a7f1e1e3339dd453338bff4f9beb6ed"
  }, {
    "url": "pwa-192x192.png",
    "revision": "521040429445eb94f4b1be3a6a1c39ce"
  }, {
    "url": "pwa-512x512.png",
    "revision": "c06a68466754b04f45ac29c9a297dff2"
  }, {
    "url": "pwa-maskable-512x512.png",
    "revision": "f313e541bf8f50e505fa9879b5d8e298"
  }, {
    "url": "assets/aistudio/edit-the-logo--remove-the-white--phedron--wordmark_25974390.png",
    "revision": "c28f12a3545dd05a2df516889add0a66"
  }, {
    "url": "manifest.webmanifest",
    "revision": "a6fab29c8e6940012830d153bf90ee82"
  }], {});
  workbox.cleanupOutdatedCaches();
  workbox.registerRoute(new workbox.NavigationRoute(workbox.createHandlerBoundToURL("index.html"), {
    denylist: [/^\/env-config\.js$/, /^\/api\//]
  }));
  workbox.registerRoute(/^https:\/\/fonts\.googleapis\.com\/.*/i, new workbox.CacheFirst({
    "cacheName": "google-fonts-cache",
    plugins: [new workbox.ExpirationPlugin({
      maxEntries: 10,
      maxAgeSeconds: 31536000
    }), new workbox.CacheableResponsePlugin({
      statuses: [0, 200]
    })]
  }), 'GET');
  workbox.registerRoute(/^https:\/\/fonts\.gstatic\.com\/.*/i, new workbox.CacheFirst({
    "cacheName": "gstatic-fonts-cache",
    plugins: [new workbox.ExpirationPlugin({
      maxEntries: 10,
      maxAgeSeconds: 31536000
    }), new workbox.CacheableResponsePlugin({
      statuses: [0, 200]
    })]
  }), 'GET');

}));
