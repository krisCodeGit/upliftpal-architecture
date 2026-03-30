// ============================================================================
// Utility Functions
// ============================================================================

const fetchJSON = async (endpoint, options = {}) => {
  const mergedHeaders = { "X-Requested-With": "XMLHttpRequest", ...(options.headers || {}) };
  const res = await fetch(endpoint, {
    credentials: "same-origin",
    ...options,
    headers: mergedHeaders,
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  return res.json();
};

const normalizeText = (value) => (value === null || value === undefined ? "" : String(value));

const escapeHTML = (value = "") =>
  normalizeText(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

const applyInlineFormatting = (text) => text.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");

const cleanText = (value = "") => applyInlineFormatting(escapeHTML(value));

// ============================================================================
// How-It-Works Video
// ============================================================================

const initHowItWorksVideo = () => {
  const section = document.getElementById("how-it-works");
  if (!section) return;
  const videoContainer = section.querySelector(".howitworks-video-card") || section;
  const videos = Array.from(videoContainer.querySelectorAll(".howitworks-video"));
  const overlay = section.querySelector("[data-role='howitworks-overlay']");
  if (!videos.length) return;

  const loadVideoSource = (video) => {
    if (!video) return;
    if (video.dataset.srcLoaded === "true") return;
    if (video.dataset.src) {
      video.src = video.dataset.src;
      video.dataset.srcLoaded = "true";
      video.preload = video.dataset.preloadHint || "auto";
      if (typeof video.load === "function") {
        video.load();
      }
    }
  };

  let currentIndex = 0;
  let started = false;

  const showVideo = (index) => {
    currentIndex = index % videos.length;
    videos.forEach((vid, idx) => {
      const isActive = idx === currentIndex;
      vid.style.display = isActive ? "block" : "none";
      vid.classList.toggle("active", isActive);
      if (isActive) {
        loadVideoSource(vid);
        const playPromise = vid.play();
        if (playPromise && typeof playPromise.catch === "function") playPromise.catch(() => {});
      } else {
        vid.pause();
      }
    });
  };

  const unmuteVideos = () => {
    videos.forEach((v) => (v.muted = false));
  };

  const pauseAllVideos = () => {
    videos.forEach((v) => v.pause());
  };

  const hideOverlay = () => {
    if (!overlay) return;
    overlay.classList.remove("show");
    overlay.style.pointerEvents = "none";
  };

  const startPlayback = () => {
    if (started) return;
    started = true;
    showVideo(currentIndex);
    videos
      .slice(1)
      .forEach((vid, index) => setTimeout(() => loadVideoSource(vid), (index + 1) * 400));
  };

  const resumeActiveVideo = () => {
    const activeVideo = section.querySelector(".howitworks-video.active");
    if (activeVideo) {
      loadVideoSource(activeVideo);
      const playPromise = activeVideo.play();
      if (playPromise && typeof playPromise.catch === "function") playPromise.catch(() => {});
    }
  };

  loadVideoSource(videos[0]);

  videos.forEach((vid, idx) => {
    vid.addEventListener("ended", () => {
      if (!started) return;
      showVideo((idx + 1) % videos.length);
    });
  });

  if (overlay) {
    overlay.classList.add("show");
    overlay.style.pointerEvents = "auto";
    overlay.addEventListener("click", () => {
      startPlayback();
      unmuteVideos();
      resumeActiveVideo();
      hideOverlay();
    });
  }

  const getVisibilityRatio = () => {
    const rect = videoContainer.getBoundingClientRect();
    const viewHeight = window.innerHeight || document.documentElement.clientHeight || 0;
    const visibleHeight = Math.min(rect.bottom, viewHeight) - Math.max(rect.top, 0);
    if (rect.height <= 0) return 0;
    return Math.max(0, Math.min(visibleHeight / rect.height, 1));
  };

  const isSectionInViewport = () => getVisibilityRatio() > 0.3;

  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.intersectionRatio >= 0.35) {
            startPlayback();
            resumeActiveVideo();
          } else if (entry.intersectionRatio <= 0.2 && started) {
            pauseAllVideos();
          }
        });
      },
      { threshold: [0, 0.2, 0.35], rootMargin: "0px 0px 0px 0px" }
    );
    observer.observe(videoContainer);
  } else {
    startPlayback();
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      pauseAllVideos();
    } else if (started) {
      if (isSectionInViewport()) {
        resumeActiveVideo();
      }
    }
  });

  const handleScroll = () => {
    if (isSectionInViewport()) {
      startPlayback();
      resumeActiveVideo();
    } else if (started) {
      pauseAllVideos();
    }
  };

  window.addEventListener("scroll", handleScroll, { passive: true });
  window.addEventListener(
    "beforeunload",
    () => {
      pauseAllVideos();
    },
    { once: true }
  );
  if (!overlay) {
    startPlayback();
  }
};

// ============================================================================
// Hero Section Dynamics
// ============================================================================

const setPanelText = (panel, text) => {
  panel.innerHTML = "";
  const lines = (text || "").split("\n");
  lines.forEach((line, index) => {
    const span = document.createElement("span");
    span.textContent = line;
    panel.appendChild(span);
    if (index !== lines.length - 1) {
      panel.appendChild(document.createElement("br"));
    }
  });
};

const cycleHeroFeed = () => {
  const liveTile = document.querySelector("[data-role='live-agent-feed']");
  if (!liveTile) return;
  const line = liveTile.querySelector(".live-line");
  if (!line) return;
  const messages = [
    "Pal is scanning Mag7 price action...",
    "Health coach is sketching tomorrow's workout...",
    "Trade desk mapping VWAP, options flow, and risk...",
    "Pal is drilling into the juiciest disclosures so you see what whales and lawmakers just did.",
    "Future-self preview warming up the render engines...",
  ];
  let index = 0;
  const swap = () => {
    index = (index + 1) % messages.length;
    line.textContent = messages[index];
  };
  setInterval(swap, 4000);
};

const rotateQuotes = () => {
  const line = document.querySelector("[data-role='quote-rotator'] .quote-line");
  if (!line) return;
  const quotes = [
    "\"Discipline is choosing between what you want now and what you want most.\"",
    "\"The market pays you to be disciplined, not right.\"",
    "\"Your body keeps the score. Feed it wins.\"",
  ];
  let index = 0;
  setInterval(() => {
    index = (index + 1) % quotes.length;
    line.textContent = quotes[index];
  }, 8000);
};

const primeTicker = () => {
  const ticker = document.querySelector("[data-role='social-ticker']");
  if (!ticker) return;
  if (ticker.dataset.duplicated === "true") return;
  ticker.innerHTML += ticker.innerHTML;
  ticker.dataset.duplicated = "true";
};

const initStickyCTA = () => {
  const bar = document.querySelector("[data-role='sticky-premium']");
  if (!bar) return;
  let lastY = window.scrollY;
  window.addEventListener("scroll", () => {
    const current = window.scrollY;
    if (current < lastY && current > 200) {
      bar.classList.add("show");
    } else {
      bar.classList.remove("show");
    }
    lastY = current;
  });
};

// ============================================================================
// Section Label Reveal
// ============================================================================

const initSectionLabelReveal = () => {
  if (typeof IntersectionObserver === "undefined") return;
  const labels = document.querySelectorAll(".section-label");
  if (!labels.length) return;
  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("visible");
          observer.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.2 }
  );
  labels.forEach((label) => observer.observe(label));
};

// ============================================================================
// Toast Auto-Dismiss (flash messages on homepage, e.g. after logout)
// ============================================================================

const initToastDismiss = () => {
  document.querySelectorAll('.flash-toast').forEach(function(toast){
    var closeBtn = toast.querySelector('.flash-toast-close');
    if (closeBtn) closeBtn.addEventListener('click', function(){ toast.remove(); });
    var isImportant = toast.classList.contains('flash-warning') || toast.classList.contains('flash-success');
    var delay = isImportant ? 10000 : 5000;
    setTimeout(function(){ toast.style.opacity = '0'; toast.style.transition = 'opacity 0.3s'; setTimeout(function(){ toast.remove(); }, 300); }, delay);
  });
};

// ============================================================================
// Bootstrap Entry Point
// ============================================================================

const bootstrapApp = () => {
  initToastDismiss();
  initHowItWorksVideo();
  initStickyCTA();
  initSectionLabelReveal();
  cycleHeroFeed();
  rotateQuotes();
  primeTicker();
};

document.addEventListener("DOMContentLoaded", bootstrapApp);
