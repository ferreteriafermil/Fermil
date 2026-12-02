-- =====================================================================================
-- Emprendimiento de Emily y Nohel: tablas privadas en Supabase.
-- Cómo usarlo: Supabase → SQL Editor → pegar todo este archivo → Run. Se puede correr más de una vez.
-- Al final muestra los dos códigos de entrada (uno para cada socio).
-- Nada de esto se puede leer sin un código válido: todo pasa por las funciones emp_*.
-- Requiere que ya se haya corrido supabase.sql (usa fermil_codigo y el freno de intentos).
-- =====================================================================================

-- 1. Socios y sus códigos
create table if not exists public.emp_socios (
  id text primary key,
  nombre text not null,
  codigo text not null unique,
  activo boolean not null default true
);
alter table public.emp_socios enable row level security;

insert into public.emp_socios (id, nombre, codigo) values
  ('emily', 'Emily', public.fermil_codigo('EMILY')),
  ('nohel', 'Nohel', public.fermil_codigo('NOHEL'))
on conflict (id) do nothing;

-- 2. Documentos del sistema (facturas, lotes, movimientos del fondo, productos nuevos, ajustes)
create table if not exists public.emp_docs (
  id text primary key,
  tipo text not null,
  datos jsonb not null default '{}'::jsonb,
  autor text,
  actualizado timestamptz not null default now(),
  borrado boolean not null default false
);
create index if not exists emp_docs_tipo on public.emp_docs (tipo);
alter table public.emp_docs enable row level security;

-- 3. Lo que sube el robot desde PLADE (solo productos del emprendimiento)
create table if not exists public.emp_productos (
  cod text primary key,
  nombre text not null,
  grupo text,
  costo numeric,          -- costo cargado en PLADE (sin IVA)
  precio numeric,         -- precio de venta de PLADE (sin IVA)
  iva numeric default 16,
  existencia numeric default 0,
  actualizado timestamptz not null default now()
);
alter table public.emp_productos enable row level security;

create table if not exists public.emp_ventas (
  fecha date not null,
  cod text not null,
  cant numeric not null default 0,
  costo numeric not null default 0,   -- costo total de lo vendido ese día
  venta numeric not null default 0,   -- venta total de ese día (sin IVA)
  primary key (fecha, cod)
);
alter table public.emp_ventas enable row level security;

create table if not exists public.emp_estado (
  clave text primary key,
  valor jsonb,
  actualizado timestamptz not null default now()
);
alter table public.emp_estado enable row level security;

-- 4. Validar el código (con el mismo freno contra adivinar códigos que usa la página de Fermil)
create or replace function public.emp_socio(p_codigo text) returns text
language plpgsql security definer set search_path = public as $$
declare
  c text := upper(trim(coalesce(p_codigo, '')));
  s text;
begin
  if public.fermil_bloqueado() then
    raise exception 'Demasiados intentos. Espera 15 minutos.' using errcode = 'P0001';
  end if;
  select id into s from public.emp_socios where codigo = c and activo;
  if s is null then
    perform public.fermil_fallo();
  end if;
  return s;
end $$;
revoke all on function public.emp_socio(text) from public, anon, authenticated;

-- 5. Entrar: devuelve todo lo que la página necesita
create or replace function public.emp_entrar(p_codigo text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare s text := public.emp_socio(p_codigo);
begin
  if s is null then return null; end if;
  return jsonb_build_object(
    'socio', s,
    'socios', (select jsonb_agg(jsonb_build_object('id', id, 'nombre', nombre) order by id) from public.emp_socios where activo),
    'docs', (select coalesce(jsonb_agg(jsonb_build_object('id', id, 'tipo', tipo, 'datos', datos, 'autor', autor, 'actualizado', actualizado)), '[]'::jsonb)
             from public.emp_docs where not borrado),
    'productos', (select coalesce(jsonb_agg(jsonb_build_array(cod, nombre, grupo, costo, precio, iva, existencia) order by cod), '[]'::jsonb) from public.emp_productos),
    'ventas', (select coalesce(jsonb_agg(jsonb_build_array(fecha, cod, cant, costo, venta) order by fecha), '[]'::jsonb)
               from public.emp_ventas where fecha > current_date - 200),
    'estado', (select coalesce(jsonb_object_agg(clave, valor), '{}'::jsonb) from public.emp_estado)
  );
end $$;

-- 6. Guardar y borrar documentos
create or replace function public.emp_guardar(p_codigo text, p_id text, p_tipo text, p_datos jsonb) returns timestamptz
language plpgsql security definer set search_path = public as $$
declare s text := public.emp_socio(p_codigo); t timestamptz := now();
begin
  if s is null then raise exception 'Código no válido' using errcode = 'P0001'; end if;
  if coalesce(p_id, '') = '' or coalesce(p_tipo, '') = '' then raise exception 'Faltan datos' using errcode = 'P0001'; end if;
  if pg_column_size(p_datos) > 400000 then raise exception 'Documento demasiado grande' using errcode = 'P0001'; end if;
  insert into public.emp_docs (id, tipo, datos, autor, actualizado, borrado) values (p_id, p_tipo, coalesce(p_datos, '{}'::jsonb), s, t, false)
  on conflict (id) do update set tipo = excluded.tipo, datos = excluded.datos, autor = excluded.autor, actualizado = excluded.actualizado, borrado = false;
  return t;
end $$;

create or replace function public.emp_borrar(p_codigo text, p_id text) returns boolean
language plpgsql security definer set search_path = public as $$
declare s text := public.emp_socio(p_codigo);
begin
  if s is null then raise exception 'Código no válido' using errcode = 'P0001'; end if;
  update public.emp_docs set borrado = true, autor = s, actualizado = now() where id = p_id;
  return found;
end $$;

grant execute on function public.emp_entrar(text) to anon, authenticated;
grant execute on function public.emp_guardar(text, text, text, jsonb) to anon, authenticated;
grant execute on function public.emp_borrar(text, text) to anon, authenticated;

-- 7. Los códigos de entrada (guárdalos; no se muestran en ninguna otra parte)
select nombre as socio, codigo from public.emp_socios order by nombre;
