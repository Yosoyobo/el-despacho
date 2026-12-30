"""URLconf de pruebas: monta solo La Gerencia (Directorio, Ajustes, API/Inventario).

Activar con `@override_settings(ROOT_URLCONF="tests.urls_gerencia")` en tests
marcados con `@pytest.mark.gerencia`.
"""

from apps.interfono_admin.views import perfil_notificaciones as _perfil_notif
from apps.legal.views import acerca as _acerca
from django.urls import include, path
from django.views.generic import TemplateView

from interfono.urls_compartidas import urlpatterns_suscripcion, urlpatterns_sw
from lib.medios_views import urlpatterns_medios
from lib.salud_views import salud

urlpatterns = [
    # El monitor del taller pregunta aquí (ver docs/MONITOR_SALUD.md).
    path("salud", salud, name="salud"),
    # El Almacén: respaldo si El Portero no encuentra el derivado en disco.
    *urlpatterns_medios,
    *urlpatterns_sw,
    *urlpatterns_suscripcion,
    path("", include("auth_google.urls", namespace="google_oauth")),
    path("interfono/", include("apps.interfono_admin.urls")),
    path("perfil/notificaciones/", _perfil_notif, name="interfono-perfil"),
    path("", include("apps.gerencia_home.urls")),
    path("", include("apps.auth_gerencia.urls")),
    path("directorio/", include("apps.el_directorio.urls")),
    path("ajustes/", include("apps.los_ajustes.urls")),
    path("acerca/", _acerca, name="acerca"),
    path("legal/", include("apps.legal.urls")),
    # Pre-S2b.2: catálogo y buzón viven en Taller. En Gerencia solo redirects
    # — los tests del redirect están en tests/gerencia/test_rearquitectura.py.
    path("buzon/clientes/", TemplateView.as_view(template_name="buzon_admin/clientes_proximamente.html"),
         name="buzon-admin-clientes-proximamente"),
    path("buzon/", include("apps.buzon_admin.urls")),
    path("catalogos/", include("apps.centros_costo.urls")),
    path("catalogos/", include("apps.estados_proyecto.urls")),
    path("catalogos/", include("apps.estados_cotizacion.urls")),
    path("catalogos/", include("apps.estados_tarea.urls")),
    path("catalogos/", include("apps.motivos_cancelacion.urls")),
    path("", include("campanas.urls")),
    path("catalogos/", include("apps.estados_buzon.urls")),
    path("catalogos/", include("apps.tipos_buzon.urls")),
    # Buzón #152: las mismas pantallas de El Taller (permiso `catalogo.gestionar_categorias`).
    path("catalogos/categorias-proveedor/", include("apps.el_catalogo.urls_categorias_proveedor")),
    path("", include("apps.checador_admin.urls")),
    # Para que la sidebar compartida pueda hacer `{% url 'tesoreria:...' %}`
    # incluso bajo el urlconf de Gerencia en tests, montamos la app a un
    # prefijo que jamás se visitará desde Gerencia real (los enlaces los
    # absorberá el redirect a Taller en producción).
    path("__tesoreria_for_url_reverse__/", include("apps.tesoreria.urls", namespace="tesoreria")),
    path("__cotizaciones_for_url_reverse__/", include("apps.cotizaciones.urls", namespace="cotizaciones")),
    path("__facturacion_for_url_reverse__/", include("apps.facturacion.urls", namespace="facturacion")),
    path("__contaduria_for_url_reverse__/", include("apps.contaduria.urls", namespace="contaduria")),
    # La sidebar compartida referencia `{% url 'chalan-chat' %}` (El Dictado/Chat).
    path("__chalan_for_url_reverse__/", include("apps.el_dictado.urls")),
    # …y `{% url 'taller-analisis' %}` (El Análisis, S-Chalan-Analisis).
    path("__taller_home_for_url_reverse__/", include("apps.taller_home.urls")),
    path("site/", include("apps.el_site.urls")),
    path("chalanes/", include("apps.los_chalanes.urls", namespace="los_chalanes")),
    path("proximamente/", include("proximamente.urls", namespace="proximamente")),
    path("api/", include("referencias.urls", namespace="referencias")),
    path("", include("apps.api.urls")),
]
