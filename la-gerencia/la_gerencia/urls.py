from apps.buzon_admin import handlers as _err
from apps.interfono_admin.views import perfil_notificaciones as _perfil_notif
from apps.legal.views import acerca as _acerca
from django.conf import settings
from django.urls import include, path, re_path

from interfono.urls_compartidas import urlpatterns_suscripcion, urlpatterns_sw
from lib.aviso_deploy_views import banner_deploy, semaforo_deploy
from lib.medios_views import urlpatterns_medios
from lib.salud_views import salud


def _redirect_a_taller(prefijo: str):
    """Devuelve view function que redirige `prefijo + resto` a Taller."""
    from django.http import HttpResponseRedirect

    def _vista(request, resto: str = ""):
        base = getattr(settings, "TALLER_URL", "https://taller.learningcenter.mx/").rstrip("/") + "/"
        destino = f"{base}{prefijo.strip('/')}/{resto}"
        if request.META.get("QUERY_STRING"):
            destino += "?" + request.META["QUERY_STRING"]
        return HttpResponseRedirect(destino)
    return _vista

urlpatterns = [
    # El monitor del taller pregunta aquí (ver docs/MONITOR_SALUD.md).
    path("salud", salud, name="salud"),
    # El Almacén: respaldo si El Portero no encuentra el derivado en disco.
    *urlpatterns_medios,
    path("sistema/aviso-deploy/", banner_deploy, name="aviso-deploy"),
    path("sistema/aviso-deploy/semaforo/", semaforo_deploy, name="aviso-deploy-semaforo"),
    *urlpatterns_sw,
    *urlpatterns_suscripcion,
    path("", include("auth_google.urls", namespace="google_oauth")),
    path("interfono/", include("apps.interfono_admin.urls")),
    path("perfil/notificaciones/", _perfil_notif, name="interfono-perfil"),
    path("", include("apps.gerencia_home.urls")),
    path("", include("apps.auth_gerencia.urls")),
    path("directorio/", include("apps.el_directorio.urls")),
    path("ajustes/", include("apps.los_ajustes.urls")),
    # Portada pública de la app: es la "Application home page" del cliente OAuth
    # (la verificación de Google exige que explique el propósito). Sin login.
    path("acerca/", _acerca, name="acerca"),
    path("legal/", include("apps.legal.urls")),
    # Pre-S2b.2: Catálogo y Buzón viven en El Taller. Aquí solo redirects
    # para preservar bookmarks viejos.
    re_path(r"^catalogo/(?P<resto>.*)$", _redirect_a_taller("catalogo/")),
    re_path(r"^buzon/(?P<resto>.*)$", _redirect_a_taller("buzon/")),
    path("catalogos/", include("apps.centros_costo.urls")),
    path("catalogos/", include("apps.estados_proyecto.urls")),
    path("catalogos/", include("apps.estados_cotizacion.urls")),
    path("catalogos/", include("apps.estados_tarea.urls")),
    path("catalogos/", include("apps.motivos_cancelacion.urls")),
    path("catalogos/", include("apps.estados_buzon.urls")),
    path("catalogos/", include("apps.tipos_buzon.urls")),
    # Buzón #152: las mismas pantallas de El Taller (permiso `catalogo.gestionar_categorias`).
    path("catalogos/categorias-proveedor/", include("apps.el_catalogo.urls_categorias_proveedor")),
    path("", include("apps.checador_admin.urls")),
    path("site/", include("apps.el_site.urls")),
    path("chalanes/", include("apps.los_chalanes.urls", namespace="los_chalanes")),
    path("proximamente/", include("proximamente.urls", namespace="proximamente")),
    path("api/", include("referencias.urls", namespace="referencias")),
    path("", include("apps.api.urls")),
]

handler404 = _err.handler404
handler500 = _err.handler500
