-- =============================================================================
-- erp-support-agent · Datos semilla 100 % FICTICIOS
-- Marcas, empresas, CUITs, emails y teléfonos son inventados.
--   - Emails en @example.com (dominio reservado para ejemplos, RFC 2606).
--   - CUITs inventados: respetan el formato XX-XXXXXXXX-X, pero el dígito
--     verificador no está calculado (no corresponden a nadie a propósito).
--
-- Re-ejecutable: primero VACÍA las tablas del ERP y reinicia los ids.
-- ⚠️ Solo correr en la base de este proyecto.
-- =============================================================================

begin;  -- todo o nada: si algo falla, no queda la base a medio cargar

truncate tickets, pedido_items, pedidos, productos_sobre_pedido, stock,
         productos, clientes
restart identity cascade;

-- ---------------------------------------------------------------------------
-- Productos (marcas ficticias: Voltrak, Ferrum, Kronos, Andina). Precios en ARS.
-- ---------------------------------------------------------------------------
insert into productos (sku, nombre, marca, categoria, descripcion, precio, garantia_meses, activo) values
('TAL-VOL-650', 'Taladro percutor 650 W',              'Voltrak', 'taladros',       'Mandril 13 mm, velocidad variable, función percutor.',      89900.00, 12, true),
('TAL-VOL-18V', 'Taladro atornillador inalámbrico 18 V','Voltrak', 'taladros',       'Sin batería incluida. Compatible con baterías Voltrak 18 V.', 154500.00, 24, true),
('TAL-FER-850', 'Taladro percutor 850 W',              'Ferrum',  'taladros',       'Uso intensivo, empuñadura auxiliar y tope de profundidad.', 112000.00, 12, true),
('AMO-VOL-115', 'Amoladora angular 115 mm 850 W',      'Voltrak', 'amoladoras',     'Disco 115 mm, traba de eje, protector ajustable.',           78500.00, 12, true),
('AMO-KRO-230', 'Amoladora angular 230 mm 2200 W',     'Kronos',  'amoladoras',     'Arranque suave, disco 230 mm, uso profesional.',            198000.00, 24, true),
('SIE-KRO-185', 'Sierra circular 185 mm 1500 W',       'Kronos',  'sierras',        'Corte a 45°, guía paralela, hoja de 24 dientes.',           176000.00, 24, true),
('SIE-FER-CAL', 'Sierra caladora 650 W',               'Ferrum',  'sierras',        'Movimiento pendular de 4 niveles.',                          69900.00, 12, true),
('ROT-KRO-SDS', 'Rotomartillo SDS Plus 800 W',         'Kronos',  'rotomartillos',  '3 modos: taladro, percutor y cincelado. Energía 2,7 J.',     245000.00, 24, true),
('LIJ-AND-ORB', 'Lijadora orbital 300 W',              'Andina',  'lijadoras',      'Base 1/4 de hoja, bolsa recolectora de polvo.',               45600.00,  6, true),
('HID-AND-1600','Hidrolavadora 1600 W',                'Andina',  'hidrolavadoras', 'Presión máxima 120 bar, manguera 5 m.',                      132000.00,  6, true),
('COM-KRO-50L', 'Compresor 50 L 2 HP',                 'Kronos',  'compresores',    'Lubricado, presión máxima 8 bar.',                          389000.00, 12, true),
('SOL-FER-200', 'Soldadora inverter 200 A',            'Ferrum',  'soldadoras',     'Electrodo 1,6 a 4 mm, incluye pinza y careta.',             215000.00, 12, true),
('BAT-VOL-18V', 'Batería 18 V 4 Ah',                   'Voltrak', 'accesorios',     'Ion-litio, compatible con toda la línea Voltrak 18 V.',      58000.00,  6, true),
('DIS-AND-115', 'Disco de corte 115 mm (pack x10)',    'Andina',  'accesorios',     'Para metal. Consumible: sin garantía por desgaste.',          12500.00,  0, true),
('TAL-VOL-500', 'Taladro 500 W',                       'Voltrak', 'taladros',       'Modelo discontinuado. Reemplazado por TAL-VOL-650.',          54000.00, 12, false);

-- ---------------------------------------------------------------------------
-- Stock inmediato. Casos cubiertos a propósito para probar `consultar_stock`:
--   con stock · stock bajo · stock 0 con fallback sobre pedido · agotado sin
--   fallback (HID) · sin fila de stock (solo sobre pedido) · producto inactivo
-- ---------------------------------------------------------------------------
insert into stock (producto_id, cantidad, deposito)
select p.id, v.cantidad, v.deposito
from (values
    ('TAL-VOL-650',  25, 'Central'),
    ('TAL-VOL-18V',   8, 'Central'),
    ('TAL-FER-850',   0, 'Central'),   -- 0 → fallback a sobre pedido
    ('AMO-VOL-115',  40, 'Central'),
    ('AMO-KRO-230',   3, 'Norte'),     -- stock bajo, otro depósito
    ('SIE-FER-CAL',  12, 'Central'),
    ('ROT-KRO-SDS',   0, 'Central'),   -- 0 → fallback a sobre pedido
    ('LIJ-AND-ORB',  18, 'Central'),
    ('HID-AND-1600',  0, 'Central'),   -- 0 y SIN sobre pedido → agotado
    ('SOL-FER-200',   5, 'Norte'),
    ('BAT-VOL-18V',  60, 'Central'),
    ('DIS-AND-115', 200, 'Central'),
    ('TAL-VOL-500',   2, 'Central')    -- producto inactivo
) as v (sku, cantidad, deposito)
join productos p on p.sku = v.sku;
-- SIE-KRO-185 y COM-KRO-50L no tienen fila: solo se venden sobre pedido.

insert into productos_sobre_pedido (producto_id, proveedor, plazo_entrega_dias, pedido_minimo)
select p.id, v.proveedor, v.plazo, v.minimo
from (values
    ('TAL-FER-850', 'Importadora Ferrum Sudamérica',  10, 1),
    ('ROT-KRO-SDS', 'Kronos Herramientas Mayorista',  20, 1),
    ('SIE-KRO-185', 'Kronos Herramientas Mayorista',  15, 2),
    ('COM-KRO-50L', 'Kronos Herramientas Mayorista',  30, 1)
) as v (sku, proveedor, plazo, minimo)
join productos p on p.sku = v.sku;

-- ---------------------------------------------------------------------------
-- Clientes. CLI-0001 y CLI-0002 tienen nombres parecidos A PROPÓSITO:
-- sirve para probar cómo el agente maneja una búsqueda ambigua.
-- ---------------------------------------------------------------------------
insert into clientes (codigo, razon_social, cuit, tipo, email, telefono, ciudad) values
('CLI-0001', 'Ferretería El Tornillo',               '20-30111222-4', 'minorista', 'compras@eltornillo.example.com',     '+54 351 555-0101', 'Córdoba'),
('CLI-0002', 'Ferretería El Tornillo Feliz',         '20-28444555-6', 'minorista', 'ventas@tornillofeliz.example.com',   '+54 341 555-0102', 'Rosario'),
('CLI-0003', 'Construcciones Andes S.A.',            '30-71234567-1', 'empresa',   'pagos@constructoraandes.example.com','+54 261 555-0103', 'Mendoza'),
('CLI-0004', 'Distribuidora del Litoral S.R.L.',     '30-70987654-3', 'mayorista', 'compras@dlitoral.example.com',       '+54 342 555-0104', 'Santa Fe'),
('CLI-0005', 'Taller Mecánico Ruta Norte',           '20-33666777-8', 'minorista', 'taller@rutanorte.example.com',       '+54 381 555-0105', 'Tucumán'),
('CLI-0006', 'Herrajes y Bulonería Sur S.A.',        '30-70555444-9', 'mayorista', 'admin@bulonsur.example.com',         '+54 291 555-0106', 'Bahía Blanca'),
('CLI-0007', 'Mantenimiento Integral Patagonia S.R.L.','30-71888999-2','empresa',  'compras@mipatagonia.example.com',    '+54 299 555-0107', 'Neuquén'),
('CLI-0008', 'Carpintería Los Álamos',               '27-35222333-0', 'minorista', 'losalamos@carpinteria.example.com',  null,               'Mar del Plata');

-- ---------------------------------------------------------------------------
-- Pedidos: un estado distinto de cada tipo para probar `estado_pedido`.
-- ---------------------------------------------------------------------------
insert into pedidos (numero, cliente_id, estado, fecha)
select v.numero, c.id, v.estado, v.fecha::date
from (values
    ('PED-2026-0001', 'CLI-0001', 'entregado',      '2026-10-05'),
    ('PED-2026-0002', 'CLI-0003', 'entregado',      '2026-10-12'),
    ('PED-2026-0003', 'CLI-0004', 'enviado',        '2026-11-18'),
    ('PED-2026-0004', 'CLI-0002', 'en_preparacion', '2026-11-24'),
    ('PED-2026-0005', 'CLI-0006', 'confirmado',     '2026-11-25'),
    ('PED-2026-0006', 'CLI-0007', 'pendiente',      '2026-11-27'),
    ('PED-2026-0007', 'CLI-0005', 'cancelado',      '2026-11-03'),
    ('PED-2026-0008', 'CLI-0008', 'entregado',      '2026-09-20'),
    ('PED-2026-0009', 'CLI-0001', 'entregado',      '2026-11-10'),
    ('PED-2026-0010', 'CLI-0003', 'enviado',        '2026-11-21')
) as v (numero, codigo_cliente, estado, fecha)
join clientes c on c.codigo = v.codigo_cliente;

-- Items: el precio unitario se copia del catálogo al momento de la venta.
insert into pedido_items (pedido_id, producto_id, cantidad, precio_unitario)
select pe.id, pr.id, v.cantidad, pr.precio
from (values
    ('PED-2026-0001', 'TAL-VOL-650',  2),
    ('PED-2026-0001', 'DIS-AND-115',  5),
    ('PED-2026-0002', 'AMO-KRO-230',  2),
    ('PED-2026-0002', 'ROT-KRO-SDS',  1),
    ('PED-2026-0003', 'AMO-VOL-115', 10),
    ('PED-2026-0003', 'DIS-AND-115', 20),
    ('PED-2026-0004', 'TAL-VOL-18V',  1),
    ('PED-2026-0004', 'BAT-VOL-18V',  2),
    ('PED-2026-0005', 'SOL-FER-200',  2),
    ('PED-2026-0006', 'COM-KRO-50L',  1),
    ('PED-2026-0006', 'SIE-KRO-185',  2),
    ('PED-2026-0007', 'HID-AND-1600', 1),
    ('PED-2026-0008', 'SIE-FER-CAL',  1),
    ('PED-2026-0008', 'LIJ-AND-ORB',  1),
    ('PED-2026-0009', 'AMO-VOL-115',  1),
    ('PED-2026-0010', 'TAL-FER-850',  3)
) as v (numero, sku, cantidad)
join pedidos   pe on pe.numero = v.numero
join productos pr on pr.sku    = v.sku;

-- El total se CALCULA a partir de los items (no se escribe a mano):
-- así nunca queda inconsistente.
update pedidos p
set total = t.suma
from (
    select pedido_id, sum(cantidad * precio_unitario) as suma
    from pedido_items
    group by pedido_id
) t
where t.pedido_id = p.id;

-- ---------------------------------------------------------------------------
-- Tickets. TCK-0002 es un caso borde: pide devolución de un pedido entregado
-- hace más de 60 días → el manual de devoluciones dirá si corresponde o no.
-- ---------------------------------------------------------------------------
insert into tickets (numero, cliente_id, pedido_id, categoria, asunto, descripcion, estado, prioridad, created_at)
select v.numero, c.id, pe.id, v.categoria, v.asunto, v.descripcion, v.estado, v.prioridad, v.creado::timestamptz
from (values
    ('TCK-0001', 'CLI-0001', 'PED-2026-0001', 'garantia',    'Taladro percutor no enciende',
     'Uno de los dos taladros TAL-VOL-650 dejó de encender tras 3 semanas de uso.', 'en_progreso', 'alta',  '2026-10-28 10:15-03'),
    ('TCK-0002', 'CLI-0008', 'PED-2026-0008', 'devolucion',  'Quiere devolver la lijadora',
     'El cliente dice que la lijadora no le sirve y pide devolución del dinero.',     'abierto',     'media', '2026-11-26 16:40-03'),
    ('TCK-0003', 'CLI-0004', 'PED-2026-0003', 'envio',       'Consulta por demora en la entrega',
     'El pedido figura como enviado pero aún no llegó a Santa Fe.',                   'abierto',     'media', '2026-11-27 09:05-03'),
    ('TCK-0004', 'CLI-0003', 'PED-2026-0002', 'facturacion', 'Factura con razón social incorrecta',
     'La factura salió a nombre de "Construcciones Andes" sin "S.A.".',               'resuelto',    'baja',  '2026-10-15 11:30-03'),
    ('TCK-0005', 'CLI-0006', null,            'consulta',    'Disponibilidad de compresores 50 L',
     'Consulta si hay compresores de 50 L para entrega inmediata.',                   'cerrado',     'baja',  '2026-11-12 14:20-03'),
    ('TCK-0006', 'CLI-0002', 'PED-2026-0004', 'consulta',    'Cambiar dirección de entrega',
     'Pide enviar el pedido a su sucursal nueva antes del despacho.',                 'abierto',     'alta',  '2026-11-27 18:45-03')
) as v (numero, codigo_cliente, numero_pedido, categoria, asunto, descripcion, estado, prioridad, creado)
join clientes c on c.codigo = v.codigo_cliente
left join pedidos pe on pe.numero = v.numero_pedido;   -- LEFT: TCK-0005 no tiene pedido

commit;

-- Verificación rápida (debería dar 15 · 13 · 4 · 8 · 10 · 16 · 6)
select
    (select count(*) from productos)              as productos,
    (select count(*) from stock)                  as stock,
    (select count(*) from productos_sobre_pedido) as sobre_pedido,
    (select count(*) from clientes)               as clientes,
    (select count(*) from pedidos)                as pedidos,
    (select count(*) from pedido_items)           as items,
    (select count(*) from tickets)                as tickets;
