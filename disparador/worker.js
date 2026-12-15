// Disparador del robot de Ferretería Fermil (Cloudflare Worker con horario).
// GitHub a veces se salta las corridas programadas; este Worker le da la orden al robot
// a la hora exacta. Horario (en el Worker → Settings → Triggers → Cron): 0 11-23/2 * * *
// (cada 2 horas de 7:00 a. m. a 7:00 p. m., hora de Venezuela).
// Secreto que necesita (Settings → Variables and Secrets): GITHUB_TOKEN
export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(disparar(env));
  },
  // Abrir la dirección del Worker en el navegador muestra si el token sirve (no corre el robot).
  async fetch(request, env) {
    const r = await fetch('https://api.github.com/repos/ferreteriafermil/Fermil', { headers: cabeceras(env) });
    return new Response(r.ok ? 'Disparador listo: el token sirve.' : `El token no sirve (GitHub respondió ${r.status}).`,
      { headers: { 'content-type': 'text/plain; charset=utf-8' } });
  },
};

const cabeceras = env => ({
  Authorization: `Bearer ${env.GITHUB_TOKEN}`,
  Accept: 'application/vnd.github+json',
  'User-Agent': 'disparador-fermil',
});

async function disparar(env) {
  const r = await fetch('https://api.github.com/repos/ferreteriafermil/Fermil/actions/workflows/sincronizar.yml/dispatches', {
    method: 'POST',
    headers: { ...cabeceras(env), 'Content-Type': 'application/json' },
    body: JSON.stringify({ ref: 'main' }),
  });
  if (!r.ok) console.log('No se pudo disparar el robot:', r.status, await r.text());
}
