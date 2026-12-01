import home from './home.html';
import game from './game.js.txt';
import admin from './admin.html';
import adminApp from './admin.js.txt';
export default {
 async fetch(request,env){
  const path=new URL(request.url).pathname;
  if(path==='/admin-login'&&request.method==='POST')return adminLogin(request,env);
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
async function adminLogin(request,env){
 const headers={'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'};
 const result=(status,data)=>new Response(JSON.stringify(data),{status,headers});
 if(request.headers.get('Origin')!==new URL(request.url).origin)return result(403,{error:'İstek reddedildi.'});
 if(!env.ADMIN_LOGIN_NAME||!env.ADMIN_LOGIN_EMAIL)return result(503,{error:'Yönetici hesabı henüz etkinleştirilmedi.'});
 if(!request.headers.get('Content-Type')?.includes('application/json'))return result(415,{error:'Geçersiz istek.'});
 try{
  const raw=await request.text();if(raw.length>2048)return result(413,{error:'Geçersiz istek.'});
  const {username,password}=JSON.parse(raw);
  if(typeof username!=='string'||typeof password!=='string'||password.length>256||username.trim()!==env.ADMIN_LOGIN_NAME)return result(401,{error:'Kullanıcı adı veya parola hatalı.'});
  const r=await fetch(env.PUBLIC_SUPABASE_URL+'/auth/v1/token?grant_type=password',{method:'POST',headers:{'Content-Type':'application/json','apikey':env.PUBLIC_SUPABASE_KEY},body:JSON.stringify({email:env.ADMIN_LOGIN_EMAIL,password})});
  if(!r.ok)return result(r.status===429?429:401,{error:r.status===429?'Çok fazla deneme. Daha sonra tekrar dene.':'Kullanıcı adı veya parola hatalı.'});
  const data=await r.json();if(!data.access_token||!data.refresh_token)return result(401,{error:'Giriş yapılamadı.'});
  const check=await fetch(env.PUBLIC_SUPABASE_URL+'/rest/v1/rpc/game_action',{method:'POST',headers:{'Content-Type':'application/json','apikey':env.PUBLIC_SUPABASE_KEY,'Authorization':'Bearer '+data.access_token},body:JSON.stringify({action:'state',payload:{}})});
  if(!check.ok||!(await check.json()).admin)return result(403,{error:'Yönetici yetkisi gerekli.'});
  return result(200,{access_token:data.access_token,refresh_token:data.refresh_token});
 }catch{return result(400,{error:'Giriş yapılamadı.'})}
}
