import io

import openpyxl
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db.models import OuterRef, Q, Subquery
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from movimientos.models import InventoryMovement

from .forms import (
	AcabadoForm,
	BrandForm,
	CategoryForm,
	FormatoForm,
	IndicacionesUsoForm,
	M2CajaForm,
	ProductForm,
)
from .models import Acabado, Brand, Category, Formato, IndicacionesUso, M2Caja, Product


def _last_product_movement_subquery():
	return (
		InventoryMovement.objects.filter(
			Q(product_id=OuterRef("pk")) | Q(details__product_id=OuterRef("pk"))
		)
		.order_by("-date", "-pk")
		.values("date")[:1]
	)


class InventoryAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
	def test_func(self):
		user = self.request.user
		return user.is_admin or user.is_almacen


class ProductListView(InventoryAccessMixin, ListView):
	model = Product
	template_name = "productos/product_list.html"
	context_object_name = "products"
	paginate_by = 10

	def get_queryset(self):
		queryset = super().get_queryset().select_related(
			"category", "brand", "formato", "acabado"
		).annotate(last_movement_at=Subquery(_last_product_movement_subquery()))
		search = self.request.GET.get("q", "").strip()
		stock_filter = self.request.GET.get("stock", "todos")
		category_filter = self.request.GET.get("category", "")
		brand_filter = self.request.GET.get("brand", "")
		formato_filter = self.request.GET.get("formato", "")
		acabado_filter = self.request.GET.get("acabado", "")

		if search:
			queryset = queryset.filter(
				Q(name__icontains=search)
				| Q(description__icontains=search)
				| Q(color__icontains=search)
				| Q(category__name__icontains=search)
				| Q(brand__name__icontains=search)
			)

		if stock_filter == "con_stock":
			queryset = queryset.filter(stock__gt=0)
		elif stock_filter == "sin_stock":
			queryset = queryset.filter(stock__lte=0)
		if category_filter:
			queryset = queryset.filter(category_id=category_filter)
		if brand_filter:
			queryset = queryset.filter(brand_id=brand_filter)
		if formato_filter:
			queryset = queryset.filter(formato_id=formato_filter)
		if acabado_filter:
			queryset = queryset.filter(acabado_id=acabado_filter)

		return queryset

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		context["search_query"] = self.request.GET.get("q", "").strip()
		context["stock_filter"] = self.request.GET.get("stock", "todos")
		context["category_filter"] = self.request.GET.get("category", "")
		context["brand_filter"] = self.request.GET.get("brand", "")
		context["formato_filter"] = self.request.GET.get("formato", "")
		context["acabado_filter"] = self.request.GET.get("acabado", "")
		context["categories"] = Category.objects.all()
		context["brands"] = Brand.objects.all()
		context["formatos"] = Formato.objects.all()
		context["acabados"] = Acabado.objects.all()
		for product in context["products"]:
			if product.last_movement_at:
				last_movement_date = timezone.localtime(product.last_movement_at).date()
				product.days_without_movement = (timezone.localdate() - last_movement_date).days
			else:
				product.days_without_movement = None
		return context


class ProductExportExcelView(InventoryAccessMixin, View):
	def get(self, request, *args, **kwargs):
		queryset = Product.objects.select_related(
			"category", "brand", "formato", "acabado", "metros_cuadrados_por_caja"
		).annotate(last_movement_at=Subquery(_last_product_movement_subquery())).order_by("name")
		search = request.GET.get("q", "").strip()
		stock_filter = request.GET.get("stock", "todos")
		category_filter = request.GET.get("category", "")
		brand_filter = request.GET.get("brand", "")
		formato_filter = request.GET.get("formato", "")
		acabado_filter = request.GET.get("acabado", "")

		if search:
			queryset = queryset.filter(
				Q(name__icontains=search)
				| Q(description__icontains=search)
				| Q(color__icontains=search)
				| Q(category__name__icontains=search)
				| Q(brand__name__icontains=search)
			)

		if stock_filter == "con_stock":
			queryset = queryset.filter(stock__gt=0)
		elif stock_filter == "sin_stock":
			queryset = queryset.filter(stock__lte=0)
		if category_filter:
			queryset = queryset.filter(category_id=category_filter)
		if brand_filter:
			queryset = queryset.filter(brand_id=brand_filter)
		if formato_filter:
			queryset = queryset.filter(formato_id=formato_filter)
		if acabado_filter:
			queryset = queryset.filter(acabado_id=acabado_filter)

		wb = openpyxl.Workbook()
		ws = wb.active
		ws.title = "Productos"

		headers = ["Código", "Nombre", "Descripción", "Categoría", "Marca", "Formato", "Acabado", "m²/caja", "Estado", "Stock (m²)", "Cajas", "Días sin movimiento"]
		ws.append(headers)

		for product in queryset:
			days_without_movement = (
				(timezone.localdate() - timezone.localtime(product.last_movement_at).date()).days
				if product.last_movement_at
				else "Sin movimientos"
			)
			ws.append([
				product.code or "",
				product.name,
				product.description or "",
				str(product.category) if product.category else "",
				str(product.brand) if product.brand else "",
				str(product.formato) if product.formato else "",
				str(product.acabado) if product.acabado else "",
				str(product.metros_cuadrados_por_caja) if product.metros_cuadrados_por_caja else "",
				"Activo" if product.is_active else "Inactivo",
				float(product.stock),
				product.stock_en_cajas if product.stock_en_cajas is not None else "",
				days_without_movement,
			])

		output = io.BytesIO()
		wb.save(output)
		output.seek(0)

		response = HttpResponse(
			output.read(),
			content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
		)
		response["Content-Disposition"] = 'attachment; filename="productos.xlsx"'
		return response


class ProductCreateView(InventoryAccessMixin, CreateView):
	model = Product
	form_class = ProductForm
	template_name = "productos/product_form.html"
	success_url = reverse_lazy("productos:list")

	def get_form_kwargs(self):
		kwargs = super().get_form_kwargs()
		kwargs["user"] = self.request.user
		return kwargs


class ProductUpdateView(InventoryAccessMixin, UpdateView):
	model = Product
	form_class = ProductForm
	template_name = "productos/product_form.html"
	success_url = reverse_lazy("productos:list")

	def get_form_kwargs(self):
		kwargs = super().get_form_kwargs()
		kwargs["user"] = self.request.user
		return kwargs


class ProductDeleteView(InventoryAccessMixin, DeleteView):
	model = Product
	template_name = "productos/product_confirm_delete.html"
	success_url = reverse_lazy("productos:list")

	def post(self, request, *args, **kwargs):
		self.object = self.get_object()
		self.object.is_active = not self.object.is_active
		self.object.save(update_fields=["is_active", "updated_at"])
		if self.object.is_active:
			messages.success(request, "Producto activado correctamente.")
		else:
			messages.warning(request, "Producto desactivado correctamente.")
		return redirect(self.success_url)


class CategoryListView(InventoryAccessMixin, ListView):
	model = Category
	template_name = "productos/category_list.html"
	context_object_name = "categories"


class CategoryCreateView(InventoryAccessMixin, CreateView):
	model = Category
	form_class = CategoryForm
	template_name = "productos/category_form.html"
	success_url = reverse_lazy("productos:categories")


class CategoryUpdateView(InventoryAccessMixin, UpdateView):
	model = Category
	form_class = CategoryForm
	template_name = "productos/category_form.html"
	success_url = reverse_lazy("productos:categories")


class CategoryDeleteView(InventoryAccessMixin, DeleteView):
	model = Category
	template_name = "productos/category_confirm_delete.html"
	success_url = reverse_lazy("productos:categories")

	def post(self, request, *args, **kwargs):
		self.object = self.get_object()
		self.object.is_active = not self.object.is_active
		self.object.save(update_fields=["is_active"])
		if self.object.is_active:
			messages.success(request, "Categoria activada correctamente.")
		else:
			messages.warning(request, "Categoria desactivada correctamente.")
		return redirect(self.success_url)



class BrandListView(InventoryAccessMixin, ListView):
	model = Brand
	template_name = "productos/brand_list.html"
	context_object_name = "brands"


class BrandCreateView(InventoryAccessMixin, CreateView):
	model = Brand
	form_class = BrandForm
	template_name = "productos/brand_form.html"
	success_url = reverse_lazy("productos:brands")


class BrandUpdateView(InventoryAccessMixin, UpdateView):
	model = Brand
	form_class = BrandForm
	template_name = "productos/brand_form.html"
	success_url = reverse_lazy("productos:brands")


class BrandDeleteView(InventoryAccessMixin, DeleteView):
	model = Brand
	template_name = "productos/brand_confirm_delete.html"
	success_url = reverse_lazy("productos:brands")

	def post(self, request, *args, **kwargs):
		self.object = self.get_object()
		self.object.is_active = not self.object.is_active
		self.object.save(update_fields=["is_active"])
		if self.object.is_active:
			messages.success(request, "Marca activada correctamente.")
		else:
			messages.warning(request, "Marca desactivada correctamente.")
		return redirect(self.success_url)


class FormatoListView(InventoryAccessMixin, ListView):
	model = Formato
	template_name = "productos/formato_list.html"
	context_object_name = "formatos"


class FormatoCreateView(InventoryAccessMixin, CreateView):
	model = Formato
	form_class = FormatoForm
	template_name = "productos/formato_form.html"
	success_url = reverse_lazy("productos:formatos")


class FormatoUpdateView(InventoryAccessMixin, UpdateView):
	model = Formato
	form_class = FormatoForm
	template_name = "productos/formato_form.html"
	success_url = reverse_lazy("productos:formatos")


class FormatoDeleteView(InventoryAccessMixin, DeleteView):
	model = Formato
	template_name = "productos/formato_confirm_delete.html"
	success_url = reverse_lazy("productos:formatos")

	def post(self, request, *args, **kwargs):
		self.object = self.get_object()
		self.object.is_active = not self.object.is_active
		self.object.save(update_fields=["is_active"])
		if self.object.is_active:
			messages.success(request, "Formato activado correctamente.")
		else:
			messages.warning(request, "Formato desactivado correctamente.")
		return redirect(self.success_url)


class AcabadoListView(InventoryAccessMixin, ListView):
	model = Acabado
	template_name = "productos/acabado_list.html"
	context_object_name = "acabados"


class AcabadoCreateView(InventoryAccessMixin, CreateView):
	model = Acabado
	form_class = AcabadoForm
	template_name = "productos/acabado_form.html"
	success_url = reverse_lazy("productos:acabados")


class AcabadoUpdateView(InventoryAccessMixin, UpdateView):
	model = Acabado
	form_class = AcabadoForm
	template_name = "productos/acabado_form.html"
	success_url = reverse_lazy("productos:acabados")


class AcabadoDeleteView(InventoryAccessMixin, DeleteView):
	model = Acabado
	template_name = "productos/acabado_confirm_delete.html"
	success_url = reverse_lazy("productos:acabados")

	def post(self, request, *args, **kwargs):
		self.object = self.get_object()
		self.object.is_active = not self.object.is_active
		self.object.save(update_fields=["is_active"])
		if self.object.is_active:
			messages.success(request, "Acabado activado correctamente.")
		else:
			messages.warning(request, "Acabado desactivado correctamente.")
		return redirect(self.success_url)


class IndicacionesUsoListView(InventoryAccessMixin, ListView):
	model = IndicacionesUso
	template_name = "productos/indicaciones_uso_list.html"
	context_object_name = "indicaciones"


class IndicacionesUsoCreateView(InventoryAccessMixin, CreateView):
	model = IndicacionesUso
	form_class = IndicacionesUsoForm
	template_name = "productos/indicaciones_uso_form.html"
	success_url = reverse_lazy("productos:indicaciones")


class IndicacionesUsoUpdateView(InventoryAccessMixin, UpdateView):
	model = IndicacionesUso
	form_class = IndicacionesUsoForm
	template_name = "productos/indicaciones_uso_form.html"
	success_url = reverse_lazy("productos:indicaciones")


class IndicacionesUsoDeleteView(InventoryAccessMixin, DeleteView):
	model = IndicacionesUso
	template_name = "productos/indicaciones_uso_confirm_delete.html"
	success_url = reverse_lazy("productos:indicaciones")

	def post(self, request, *args, **kwargs):
		self.object = self.get_object()
		self.object.is_active = not self.object.is_active
		self.object.save(update_fields=["is_active"])
		if self.object.is_active:
			messages.success(request, "Indicaciones de uso activadas correctamente.")
		else:
			messages.warning(request, "Indicaciones de uso desactivadas correctamente.")
		return redirect(self.success_url)


class M2CajaListView(InventoryAccessMixin, ListView):
	model = M2Caja
	template_name = "productos/m2caja_list.html"
	context_object_name = "m2cajas"


class M2CajaCreateView(InventoryAccessMixin, CreateView):
	model = M2Caja
	form_class = M2CajaForm
	template_name = "productos/m2caja_form.html"
	success_url = reverse_lazy("productos:m2cajas")


class M2CajaUpdateView(InventoryAccessMixin, UpdateView):
	model = M2Caja
	form_class = M2CajaForm
	template_name = "productos/m2caja_form.html"
	success_url = reverse_lazy("productos:m2cajas")


class M2CajaDeleteView(InventoryAccessMixin, DeleteView):
	model = M2Caja
	template_name = "productos/m2caja_confirm_delete.html"
	success_url = reverse_lazy("productos:m2cajas")

	def post(self, request, *args, **kwargs):
		self.object = self.get_object()
		self.object.is_active = not self.object.is_active
		self.object.save(update_fields=["is_active"])
		if self.object.is_active:
			messages.success(request, "m² por caja activado correctamente.")
		else:
			messages.warning(request, "m² por caja desactivado correctamente.")
		return redirect(self.success_url)
		if self.object.is_active:
			messages.success(request, "Marca activada correctamente.")
		else:
			messages.warning(request, "Marca desactivada correctamente.")
		return redirect(self.success_url)
