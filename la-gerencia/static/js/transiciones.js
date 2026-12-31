// Transiciones del UI (Dic 2026, maqueta aprobada por Oscar). Copia idéntica en
// El Taller y La Gerencia; todo se activa por atributos, sin librerías. El
// movimiento vive en css/transiciones.css, que se apaga con «reducir movimiento».
//
//   data-mantener="¿Eliminar…?"  botón que se mantiene presionado (type="button")
//   data-desliza="nombre"        pestañas; la activa lleva `aria-current`
//   data-esqueleto="id-molde"    hueco de HTMX que muestra <template id> al esperar
//   data-llega                   hueco cuya PRIMERA carga entra suave
//   data-iman-auto               contenedor cuyo botón principal atrae al ratón
(function () {
  'use strict';
  var quieto = window.matchMedia('(prefers-reduced-motion: reduce)');

  // --- Interruptor: la bolita se aplasta al llegar ---
  document.addEventListener('change', function (e) {
    if (!e.target.matches('input[type="checkbox"].peer')) return;
    var bola = e.target.parentElement.querySelector('.interruptor-bola');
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

  // --- El botón se vuelve la barra (lo mueve la subida real, ver ui.js) ---
  function estadoSubida(form, texto) {
    var s = form.querySelector('[data-subida-estado]');
    if (!s) {
      s = document.createElement('span');
      s.className = 'sr-only'; s.setAttribute('role', 'status'); s.setAttribute('data-subida-estado', '');
      form.appendChild(s);
    }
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
    estadoSubida(e.target, 'Listo');
  });
  function quitarBarra() {
    document.querySelectorAll('.boton-barra').forEach(function (b) {
      b.classList.remove('boton-barra', 'boton-barra-lista');
    });
  }
  document.addEventListener('subida:fallo', quitarBarra);
  window.addEventListener('pageshow', quitarBarra);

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
      if (!e.target.closest('a[href]')) return;
      try { sessionStorage.setItem(clave, JSON.stringify(activa())); } catch (_) { /* noop */ }
    });
    new MutationObserver(function () { colocar(true); })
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

  // --- El botón principal atrae al ratón ---
  function montarIman() {
    var caja = document.querySelector('[data-iman-auto]');
    if (!caja || !window.matchMedia('(hover: hover) and (pointer: fine)').matches) return;
    var b = Array.prototype.find.call(caja.querySelectorAll('.btn-primario'), function (x) {
      return !x.closest('form, table, #modal-slot, [data-modal]');
    });
    if (!b) return;
    b.classList.add('iman');
    var ox = 0, oy = 0;
    document.addEventListener('pointermove', function (e) {
      if (quieto.matches || e.pointerType !== 'mouse') return;
      var r = b.getBoundingClientRect();
      var dx = e.clientX - (r.left - ox + r.width / 2), dy = e.clientY - (r.top - oy + r.height / 2);
      var cerca = !e.buttons && Math.abs(dx) < r.width / 2 + 36 && Math.abs(dy) < r.height / 2 + 36;
      if (!cerca && !ox && !oy) return;
      ox = cerca ? dx * 0.22 : 0; oy = cerca ? dy * 0.3 : 0;
      b.classList.toggle('iman-cerca', cerca);
      b.style.translate = ox + 'px ' + oy + 'px';
    }, { passive: true });
  }

  function montar() { document.querySelectorAll('[data-desliza]').forEach(montarDesliza); }
  function iniciar() { montar(); montarIman(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
  else iniciar();
  document.addEventListener('htmx:afterSwap', montar);
})();
