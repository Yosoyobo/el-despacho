// Transiciones del UI (Dic 2026, maqueta aprobada por Oscar). Copia idéntica en
// El Taller, La Gerencia y La Recepción. Valen para TODA la plataforma: la subida
// de archivos, el imán y los modales no se marcan; lo demás, por atributos. El
// movimiento vive en css/transiciones.css, que se apaga con «reducir movimiento».
//
//   data-mantener="¿Eliminar…?"  botón que se mantiene presionado (type="button")
//   data-desliza="nombre"        pestañas; la activa lleva `aria-current`
//   data-esqueleto="id-molde"    hueco de HTMX que muestra <template id> al esperar
//   data-llega                   hueco cuya PRIMERA carga entra suave
(function () {
  'use strict';
  var quieto = window.matchMedia('(prefers-reduced-motion: reduce)');

  // --- Interruptor: la bolita se aplasta al llegar ---
  document.addEventListener('change', function (e) {
    if (!e.target.matches('input[type="checkbox"]:is(.peer, .interruptor)')) return;
    var bola = e.target.matches('.interruptor') ? e.target : e.target.parentElement.querySelector('.interruptor-bola');
    if (!bola) return;
    bola.classList.remove('salta');
    void bola.offsetWidth;              // reinicia la animación
    bola.classList.add('salta');
  });

  // --- Mantener presionado para confirmar ---
  // El botón es type="button": si este archivo no carga, NO borra nada.
  var DURACION = 1100;
  var mant = null;                      // { boton, capa, anim, hecho }
  function limpiarMantener() {
    if (!mant) return;
    mant.anim.cancel(); mant.capa.remove(); mant = null;
  }
  function enviarMantenido(boton) {
    if (boton.hasAttribute('hx-post')) {   // botón suelto de HTMX: hx-trigger="mantenido"
      boton.dispatchEvent(new CustomEvent('mantenido', { bubbles: true }));
      return;
    }
    boton.type = 'submit';
    try { boton.form.requestSubmit(boton); } finally { boton.type = 'button'; }
  }
  function presionar(boton) {
    if (mant && mant.hecho) return;
    if (mant && mant.boton === boton) { mant.anim.updatePlaybackRate(1); return; }
    limpiarMantener();
    var capa = document.createElement('span');
    capa.className = 'mantener-capa';
    capa.setAttribute('aria-hidden', 'true');
    capa.innerHTML = boton.innerHTML;
    boton.appendChild(capa);
    var m = mant = { boton: boton, capa: capa, hecho: false };
    m.anim = capa.animate([{ clipPath: 'inset(0 100% 0 0)' }, { clipPath: 'inset(0 0 0 0)' }],
      { duration: DURACION, fill: 'forwards' });
    m.anim.onfinish = function () {
      if (mant !== m) return;
      if (m.anim.playbackRate < 0) { limpiarMantener(); return; }
      m.hecho = true;
      enviarMantenido(boton);
      setTimeout(function () { if (mant === m) limpiarMantener(); }, 4000);  // si no navegó
    };
  }
  function soltar() { if (mant && !mant.hecho) mant.anim.updatePlaybackRate(-4); }
  function botonMantener(e) { return e.target.closest && e.target.closest('[data-mantener]'); }

  var conPuntero = false;
  document.addEventListener('pointerdown', function (e) {
    var b = botonMantener(e);
    conPuntero = !!b;
    if (!b || b.disabled || e.button) return;
    try { b.setPointerCapture(e.pointerId); } catch (_) { /* noop */ }
    presionar(b);
  });
  document.addEventListener('pointerup', soltar);
  document.addEventListener('pointercancel', soltar);
  window.addEventListener('blur', soltar);
  document.addEventListener('focusout', function (e) { if (mant && e.target === mant.boton) soltar(); });
  document.addEventListener('contextmenu', function (e) { if (botonMantener(e)) e.preventDefault(); });
  document.addEventListener('keydown', function (e) {
    // teclado: fuera de campos de texto (sólo corre sobre el botón)
    var b = botonMantener(e);
    if (!b || (e.key !== 'Enter' && e.key !== ' ')) return;
    e.preventDefault();
    if (!e.repeat && !b.disabled) presionar(b);
  });
  document.addEventListener('keyup', function (e) {
    // teclado: fuera de campos de texto (sólo corre sobre el botón)
    if (botonMantener(e) && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); soltar(); }
  });
  // Un lector de pantalla o el control por voz mandan sólo el clic: se pregunta.
  document.addEventListener('click', function (e) {
    var b = botonMantener(e);
    if (!b) return;
    e.preventDefault();
    if (!conPuntero && window.confirm(b.getAttribute('data-mantener'))) enviarMantenido(b);
    conPuntero = false;
  });
  window.addEventListener('pageshow', limpiarMantener);

  // --- El botón se vuelve la barra, con el avance REAL de la subida ---
  function traeArchivos(form) {
    return !!form && Array.prototype.some.call(form.querySelectorAll('input[type="file"]'),
      function (i) { return i.files && i.files.length; });
  }
  function contar(form, nombre, boton, p) {
    form.dispatchEvent(new CustomEvent('subida:' + nombre, { bubbles: true, detail: { boton: boton, p: p } }));
  }
  function medir(xhr, form, boton) {
    contar(form, 'avance', boton, 3);
    xhr.upload.addEventListener('progress', function (e) {
      if (e.lengthComputable) contar(form, 'avance', boton, Math.round((e.loaded / e.total) * 100));
    });
  }
  // Formularios clásicos. En `window` y al final: si la validación de la pantalla
  // canceló el envío, aquí ya viene cancelado y no se manda nada.
  window.addEventListener('submit', function (e) {
    var form = e.target, boton = e.submitter || form.querySelector('button:not([type="button"])');
    if (form.hasAttribute('data-subiendo')) { e.preventDefault(); return; }
    if (e.defaultPrevented || !boton || form.method !== 'post' || form.hasAttribute('hx-post')) return;
    if (form.target || boton.hasAttribute('formtarget') || !traeArchivos(form)) return;
    e.preventDefault();
    form.setAttribute('data-subiendo', '');
    var datos = new FormData(form);
    if (boton.name) datos.append(boton.name, boton.value);
    var xhr = new XMLHttpRequest();
    // `getAttribute`: un campo llamado «action» taparía la propiedad del formulario.
    var pedida = new URL(boton.getAttribute('formaction') || form.getAttribute('action') || window.location.href, window.location.href);
    pedida.hash = '';
    xhr.open('POST', pedida.href);
    xhr.setRequestHeader('X-Requested-With', 'XMLHttpRequest');
    medir(xhr, form, boton);
    xhr.onload = function () {
      if (xhr.responseURL && xhr.responseURL !== pedida.href) {   // Django redirigió: quedó
        contar(form, 'lista', boton);
        window.location.href = xhr.responseURL;
      } else {
        document.open(); document.write(xhr.responseText); document.close();   // con errores
      }
    };
    // No se reenvía solo: si lo que se cayó fue la respuesta, quedaría doble.
    xhr.onerror = function () { form.removeAttribute('data-subiendo'); contar(form, 'fallo', boton); };
    xhr.send(datos);
  });
  // Formularios de HTMX.
  function subidaHtmx(e) {
    var form = e.detail.elt && e.detail.elt.closest && e.detail.elt.closest('form');
    if (!traeArchivos(form)) return null;
    var ev = e.detail.requestConfig && e.detail.requestConfig.triggeringEvent;
    var boton = (ev && ev.submitter) || form.querySelector('button:not([type="button"])');
    return boton && { form: form, boton: boton };
  }
  document.addEventListener('htmx:beforeSend', function (e) {
    var s = subidaHtmx(e);
    if (s) { e.detail.xhr.despachoSubida = s; medir(e.detail.xhr, s.form, s.boton); }
  });
  document.addEventListener('htmx:afterRequest', function (e) {
    var s = e.detail.xhr && e.detail.xhr.despachoSubida;
    if (!s) return;
    var bien = e.detail.successful;
    if (s.form.isConnected) contar(s.form, bien ? 'lista' : 'fallo', s.boton);
    else document.dispatchEvent(new CustomEvent('subida:' + (bien ? 'lista' : 'fallo'), { detail: { boton: s.boton } }));
    if (bien) setTimeout(function () { quitarBarra(s.boton); }, 700);   // el formulario puede seguir ahí
  });
  function estadoSubida(form, texto) {
    var s = form.querySelector('[data-subida-estado]');
    if (!s) {
      s = document.createElement('span');
      s.setAttribute('role', 'status'); s.setAttribute('data-subida-estado', '');
      form.appendChild(s);
    }
    s.className = 'sr-only';
    if (s.textContent !== texto) s.textContent = texto;
  }
  document.addEventListener('subida:avance', function (e) {
    var b = e.detail.boton;
    b.classList.add('boton-barra');
    b.style.setProperty('--avance', e.detail.p / 100);
    estadoSubida(e.target, e.detail.p < 100 ? 'Subiendo archivos' : 'Archivos arriba, guardando');
  });
  document.addEventListener('subida:lista', function (e) {
    e.detail.boton.classList.add('boton-barra-lista');
    if (e.target !== document) estadoSubida(e.target, 'Listo');
  });
  function quitarBarra(b) { b.classList.remove('boton-barra', 'boton-barra-lista'); }
  document.addEventListener('subida:fallo', function (e) {
    quitarBarra(e.detail.boton);
    if (e.target === document || e.target.hasAttribute('hx-post')) return;   // HTMX trae su aviso
    estadoSubida(e.target, 'No se pudo subir. Revisa tu internet y vuelve a intentarlo.');
    e.target.querySelector('[data-subida-estado]').className = 'mt-2 block text-sm text-error-600 dark:text-error-400';
  });
  window.addEventListener('pageshow', function () {
    document.querySelectorAll('.boton-barra').forEach(quitarBarra);
    document.querySelectorAll('[data-subiendo]').forEach(function (f) { f.removeAttribute('data-subiendo'); });
  });

  // --- La pestaña activa se desliza ---
  function montarDesliza(nav) {
    if (nav.dataset.deslizaListo) return;
    nav.dataset.deslizaListo = '1';
    var ind = document.createElement('span');
    ind.className = 'desliza-ind';
    ind.setAttribute('aria-hidden', 'true');
    nav.insertBefore(ind, nav.firstChild);
    var clave = 'desliza:' + nav.getAttribute('data-desliza');
    var izq = 0, puesta = '';
    function poner(c, anima) {
      var der = c.l > izq;
      // La orilla que va adelante llega antes: eso es lo que la estira.
      ind.style.transition = anima
        ? 'left ' + (der ? '.42s' : '.24s') + ',right ' + (der ? '.24s' : '.42s') + ',top .3s,height .3s' : 'none';
      ind.style.left = c.l + 'px'; ind.style.right = c.r + 'px';
      ind.style.top = c.t + 'px'; ind.style.height = c.h + 'px';
      izq = c.l; puesta = JSON.stringify(c);
    }
    function activa() {
      var a = nav.querySelector('[aria-current]');
      return a && { l: a.offsetLeft, r: nav.clientWidth - a.offsetLeft - a.offsetWidth, t: a.offsetTop, h: a.offsetHeight };
    }
    function colocar(anima) {
      var c = activa();
      ind.hidden = !c;
      if (c) poner(c, anima);
    }
    // Pestañas que son enlaces: la página nueva arranca donde estaba la anterior.
    var previa = null;
    try { previa = JSON.parse(sessionStorage.getItem(clave)); sessionStorage.removeItem(clave); } catch (_) { /* noop */ }
    if (previa) { poner(previa, false); void ind.offsetWidth; }
    colocar(!!previa);
    nav.classList.add('desliza-listo');
    nav.addEventListener('click', function (e) {
      if (!e.target.closest('a[href], [hx-get], [hx-post]')) return;
      try { sessionStorage.setItem(clave, JSON.stringify(activa())); } catch (_) { /* noop */ }
    });
    new MutationObserver(function () {
      try { sessionStorage.removeItem(clave); } catch (_) { /* noop */ }   // no hubo pestañas nuevas
      colocar(true);
    })
      .observe(nav, { subtree: true, attributes: true, attributeFilter: ['aria-current'] });
    // También los hijos: la tipografía carga tarde y les cambia el ancho.
    var ro = new ResizeObserver(function () { if (JSON.stringify(activa()) !== puesta) colocar(false); });
    [nav].concat(Array.prototype.slice.call(nav.children)).forEach(function (n) { if (n !== ind) ro.observe(n); });
  }

  // --- Del esqueleto al dato ---
  function entrar(hueco) {
    hueco.classList.remove('llega');
    void hueco.offsetWidth;
    hueco.classList.add('llega');
    setTimeout(function () { hueco.classList.remove('llega'); }, 1000);
  }
  document.addEventListener('htmx:beforeRequest', function (e) {
    var hueco = e.detail.target;
    if (!hueco || !hueco.hasAttribute || !hueco.hasAttribute('data-esqueleto')) return;
    var molde = document.getElementById(hueco.getAttribute('data-esqueleto'));
    if (!molde) return;
    var vecino = document.querySelector(hueco.getAttribute('data-esqueleto-alto') || null);
    var alto = Math.max(hueco.offsetHeight, vecino ? vecino.offsetHeight : 0);
    clearTimeout(hueco.esqueletoTimer);
    hueco.esqueletoTimer = setTimeout(function () {
      hueco.style.minHeight = alto + 'px';
      hueco.replaceChildren(molde.content.cloneNode(true));
      hueco.setAttribute('aria-busy', 'true');
    }, parseInt(hueco.getAttribute('data-esqueleto-espera') || '0', 10));
  });
  function finEsqueleto(hueco) {
    clearTimeout(hueco.esqueletoTimer);
    hueco.style.minHeight = '';
    hueco.removeAttribute('aria-busy');
  }
  document.addEventListener('htmx:afterSwap', function (e) {
    var hueco = e.detail.target;
    if (!hueco || !hueco.hasAttribute) return;
    if (hueco.hasAttribute('data-esqueleto')) {
      var espero = hueco.hasAttribute('aria-busy');
      finEsqueleto(hueco);
      if (espero) entrar(hueco);
    } else if (hueco.hasAttribute('data-llega')) {
      hueco.removeAttribute('data-llega');   // los refrescos de cada minuto no parpadean
      entrar(hueco);
    }
  });
  document.addEventListener('htmx:afterRequest', function (e) {
    var hueco = e.detail.target;
    if (e.detail.successful || !hueco || !hueco.hasAttribute || !hueco.hasAttribute('data-esqueleto')) return;
    if (hueco.hasAttribute('aria-busy')) hueco.replaceChildren();   // falló: no dejar huesos
    finEsqueleto(hueco);
  });

  // --- Los botones principales atraen al ratón ---
  var iman = null, ox = 0, oy = 0;
  function soltarIman() {
    if (!iman) return;
    iman.classList.remove('iman-cerca'); iman.style.translate = '';
    iman = null; ox = oy = 0;
  }
  if (window.matchMedia('(hover: hover) and (pointer: fine)').matches) {
    document.addEventListener('pointermove', function (e) {
      if (quieto.matches || e.pointerType !== 'mouse' || e.buttons) { soltarIman(); return; }
      var cerca = null, mejor = Infinity, mx = 0, my = 0;
      document.querySelectorAll('.btn-primario').forEach(function (b) {
        if (b.disabled || b.closest('table')) return;
        var r = b.getBoundingClientRect(), x = b === iman ? ox : 0, y = b === iman ? oy : 0;
        if (!r.width) return;
        var dx = e.clientX - (r.left - x + r.width / 2), dy = e.clientY - (r.top - y + r.height / 2);
        if (Math.abs(dx) > r.width / 2 + 36 || Math.abs(dy) > r.height / 2 + 36) return;
        var d = Math.hypot(dx, dy);
        if (d < mejor) { mejor = d; cerca = b; mx = dx; my = dy; }
      });
      if (cerca !== iman) soltarIman();
      if (!cerca) return;
      iman = cerca; ox = mx * 0.22; oy = my * 0.3;
      iman.classList.add('iman', 'iman-cerca');
      iman.style.translate = ox + 'px ' + oy + 'px';
    }, { passive: true });
  }

  // --- La ventana nace de donde la picas ---
  var clicX = 0, clicY = 0;
  document.addEventListener('pointerdown', function (e) { clicX = e.clientX; clicY = e.clientY; }, true);
  document.addEventListener('htmx:beforeSwap', function (e) {
    var slot = e.detail.target;
    if (slot && slot.id === 'modal-slot') slot.despachoVacio = !slot.firstElementChild;
  });
  document.addEventListener('htmx:afterSwap', function (e) {
    var slot = e.detail.target;
    if (!slot || slot.id !== 'modal-slot' || !slot.despachoVacio) return;   // corregir un error no la reabre
    var panel = slot.querySelector(':scope > .fixed > :not([data-modal-slot-close], script)');   // no el fondo
    if (!panel) return;
    if (clicX || clicY) {
      var r = panel.getBoundingClientRect();
      panel.style.transformOrigin = (clicX - r.left) + 'px ' + (clicY - r.top) + 'px';
    }
    panel.classList.add('nace-modal');
    panel.addEventListener('animationend', function fin(ev) {
      if (ev.target !== panel) return;
      panel.removeEventListener('animationend', fin);
      panel.classList.remove('nace-modal'); panel.style.transformOrigin = '';
    });
  });

  function montar() { document.querySelectorAll('[data-desliza]').forEach(montarDesliza); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', montar);
  else montar();
  document.addEventListener('htmx:afterSwap', montar);
})();
