---
documento: uso-erp
titulo: Manual de uso del ERP (personal interno)
version: 3.1
fecha_vigencia: 2026-10-01
area: Operaciones
---

# Manual de uso del ERP

## Buscar un cliente

- Se puede buscar por **código** (formato `CLI-NNNN`), por **CUIT** o por **razón social**.
- La búsqueda por razón social es parcial: "Tornillo" encuentra todos los clientes que contengan esa palabra.
- Si la búsqueda devuelve **más de un cliente**, hay que **confirmar con el cliente cuál es** (por CUIT o ciudad) antes de dar información de pedidos o crear un ticket. Nunca se debe asumir.

## Consultar stock

- El **stock inmediato** es la mercadería disponible en depósito. Hay dos depósitos: **Central** y **Norte**. Los envíos desde el depósito Norte pueden demorar 1 día hábil más.
- Si un producto tiene stock 0, hay que verificar si se puede conseguir **sobre pedido**. En ese caso se informa el **plazo de entrega del proveedor** y la **cantidad mínima** de pedido.
- Si no hay stock y el producto no está disponible sobre pedido, se informa que está **agotado**. No se deben prometer fechas de reposición.
- Los productos marcados como **inactivos** están discontinuados: no se venden y se debe ofrecer el modelo de reemplazo si existe.

## Estados de un pedido

| Estado | Significado |
|---|---|
| pendiente | El pedido fue cargado y espera confirmación de pago o de stock. |
| confirmado | El pago y el stock están confirmados. |
| en_preparacion | El depósito está armando el pedido. |
| enviado | El pedido salió del depósito y está en manos del transporte. |
| entregado | El cliente recibió el pedido. |
| cancelado | El pedido fue anulado y no se va a entregar. |

## Modificar o cancelar un pedido

- Un pedido en estado **pendiente** o **confirmado** puede modificarse o cancelarse desde atención al cliente.
- Un pedido **en_preparacion** solo puede modificarse (por ejemplo, cambiar la dirección de entrega) con **aprobación de un supervisor**.
- Un pedido **enviado** o **entregado** no puede modificarse. Si hay un problema, se gestiona con un ticket de envío, devolución o garantía según corresponda.

## Tickets de soporte

- Categorías disponibles: **devolucion**, **garantia**, **envio**, **facturacion** y **consulta**.
- Prioridades y tiempos de primera respuesta (en horario hábil):
  - **alta**: 4 horas hábiles. Usar cuando el cliente no puede trabajar o hay un pedido urgente en riesgo.
  - **media**: 24 horas hábiles.
  - **baja**: 72 horas hábiles.
- Todo ticket debe estar asociado a un cliente. El número de pedido es obligatorio en tickets de devolución, garantía y envío.

## Acciones que requieren aprobación

Las siguientes acciones **no se pueden ejecutar sin la aprobación explícita** de un supervisor o del propio cliente, según corresponda:

- Cancelar un pedido.
- Emitir una nota de crédito o un reintegro.
- Reemplazar un producto en garantía.
- Modificar un pedido en estado en_preparacion.
- Crear un ticket en nombre de un cliente: se debe confirmar con el cliente el resumen del ticket antes de crearlo.
