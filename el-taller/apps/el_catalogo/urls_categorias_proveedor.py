"""Categorías de proveedor: las mismas pantallas en El Taller y en La Gerencia
(Buzón #152). Cada proyecto monta este archivo bajo su propio prefijo."""

from django.urls import path

from . import views

urlpatterns = [
    path("", views.categorias_proveedor_lista, name="catalogo-categorias-proveedor"),
    path("<int:pk>/editar", views.categoria_proveedor_editar, name="catalogo-categoria-proveedor-editar"),
    # LC #164: CRUD de las 19 subcategorías de proveedor.
    path("subcategorias/nueva", views.subcategoria_proveedor_nueva, name="catalogo-subcategoria-proveedor-nueva"),
    path("subcategorias/<int:pk>/editar", views.subcategoria_proveedor_editar, name="catalogo-subcategoria-proveedor-editar"),
]
