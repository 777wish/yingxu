// Runs in the separate official-site window. The site's own client handles authentication.
(async function (id, cmd) {
  "use strict";
  const origin = "https://jzzm.duanju.com";
  if (location.origin !== origin || window !== window.top) return;
  const answer = value => window.chrome.webview.postMessage({id, value});
  const planA = ["a1k","a2k"].includes(cmd.preset);
  const type = planA ? "video-enhancement-aliyun" : "video-enhancement-c";
  if (["submit","count","poll","find"].includes(cmd.op) &&
      !planA && !["low","high"].includes(cmd.preset)) return answer({error:"invalid"});
  const fields = (obj, names) => Object.fromEntries(names.filter(k => obj?.[k] != null).map(k => [k,obj[k]]));
  try {
    const sources = [...document.querySelectorAll("link[href],script[src]")].map(e => e.href || e.src)
      .concat(performance.getEntriesByType("resource").map(e => e.name));
    const src = sources.find(url => /^https:\/\/jzinnovation\.jxbaobian\.cn\/ai_comic\/production\/assets\/request-[\w-]+\.js$/.test(url));
    if (!src) return answer({error:"module"});
    const api = (await import(src)).r;
    if (typeof api !== "function") return answer({error:"module"});
    if (cmd.op === "probe") return answer({ready:true});
    const call = (route,opt) => api(route,opt,{handleAuthErrorLocally:true, noErrorToast:true});
    const identity = async () => {
      const raw = await call("GET:/user/api/getUserInfo");
      return fields({...raw,teamId:raw?.userRole?.teamId ?? raw?.teamId},
                    ["userId","teamId","orgId","userName","teamName","balance"]);
    };
    const me = await identity();
    if (!me.userId) return answer({error:"login"});
    if (cmd.op === "me") return answer(me);
    for (const k of ["userId","teamId","orgId"]) {
      if (String(me[k]??"") !== String(cmd.me[k]??"")) return answer({error:"identity"});
    }
    const tasks = "/nestjs/tasks";
    const task = obj => {
      const a = obj?.item || obj?.data || obj;
      const b = a?.payload || a?.inputPayload || {};
      const c = a?.result || {};
      return {id:a?.id ?? a?.taskId ?? c.id ?? c.taskId, type:a?.type ?? a?.taskType ?? b.type, userId:a?.userId,
        priority:a?.priority ?? b.priority, resolution:(a?.videoEnhancementParams ?? b.videoEnhancementParams)?.resolution,
        status:a?.status, progress:a?.progress, name:a?.taskName ?? a?.name ?? b.name,
        request:a?.clientRequestId ?? b.clientRequestId,
        url:a?.resultUrl || c.MediaUrl || c.aliyunTranscodeUrl || a?.outputUrl || c.outputUrl || c.mediaUrl};
    };
    switch (cmd.op) {
      case "count":
        return answer(await call("GET:"+tasks+"/running-count",{params:{type}}));
      case "oss":
        return answer(fields(await call("POST:/user/resource/getOssToken",{data:{category:"videoAssets"}}),["token","bucketName"]));
      case "submit": {
        const p = cmd.payload;
        if (!/^https:\/\/jzinnovation\.jxbaobian\.cn\/[\w-]+\/video\/[0-9a-f]{32}\.(mp4|mov|avi)$/.test(p.videoUrl)
            || !/^video-enhancement:[a-f0-9-]{36}$/.test(p.clientRequestId)
            || !(p.duration>0 && p.duration<=(planA?120:300))
            || (planA ? p.priority!=null : p.priority!==cmd.preset)
            || (cmd.preset==="a2k" ? p.videoEnhancementParams?.resolution!=="2k" : p.videoEnhancementParams!=null))
          return answer({error:"invalid"});
        const data = {...fields(p,["clientRequestId","name","fileName","videoUrl","duration","priority"]),
          ...(cmd.preset==="a2k" ? {videoEnhancementParams:{resolution:"2k"}} : {}),
          type,userId:String(me.userId),teamId:me.teamId,orgId:me.orgId,groupId:me.orgId,enablePointDeduction:true};
        const v = await call("POST:"+tasks,{data});
        return answer(task(v));
      }
      case "poll":
        if (!/^[\w-]{1,128}$/.test(cmd.task)) return answer({error:"invalid"});
        return answer(task(await call("GET:"+tasks+"/"+cmd.task)));
      case "find": {
        const v = await call("GET:"+tasks,{params:{type,userId:me.userId,page:1,size:20,name:cmd.name}});
        const list = Array.isArray(v) ? v : (v?.tasks ?? v?.items ?? v?.list ?? v?.data ?? []);
        return answer({items:list.map(task)});
      }
    }
    answer({error:"invalid"});
  } catch (e) {
    const code = String(e?.code || e?.status || "");
    answer({error:code === "401" ? "login" : code === "403" ? "denied" : "service",
      code:/^\d{1,6}$/.test(code) ? code : ""});
  }
})
