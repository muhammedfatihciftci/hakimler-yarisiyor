import home from './home.html';
import game from './game.js.txt';
import admin from './admin.html';
import adminApp from './admin.js.txt';
export default {
 async fetch(request,env){
  const path=new URL(request.url).pathname;
  if(!['GET','HEAD'].includes(request.method))return new Response('Method not allowed',{status:405});
  const headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'same-origin','X-Frame-Options':'DENY'};
  if(path==='/config.json'){
   if(!env.PUBLIC_SUPABASE_URL||!env.PUBLIC_SUPABASE_KEY)return new Response(JSON.stringify({error:'Configuration missing'}),{status:503,headers:{...headers,'Content-Type':'application/json'}});
   return new Response(JSON.stringify({url:env.PUBLIC_SUPABASE_URL,publishableKey:env.PUBLIC_SUPABASE_KEY}),{headers:{...headers,'Content-Type':'application/json'}});
  }
  const routes={'/':[home,'text/html'],'/admin':[admin,'text/html'],'/app.js':[game,'text/javascript'],'/admin.js':[adminApp,'text/javascript']};
  if(!Object.hasOwn(routes,path))return new Response('Sayfa bulunamadı',{status:404});
  const [body,mime]=routes[path];
  return new Response(request.method==='HEAD'?null:body,{headers:{...headers,'Content-Type':mime+'; charset=utf-8'}});
 }
};