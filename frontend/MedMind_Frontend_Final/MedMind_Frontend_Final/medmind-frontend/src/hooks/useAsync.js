import {useEffect,useState} from 'react'
export default function useAsync(fn,deps=[]){
  const [s,set]=useState({loading:true,data:null,error:null})
  useEffect(()=>{let ok=true;set(x=>({...x,loading:true,error:null}))
    fn().then(d=>ok&&set({loading:false,data:d,error:null})).catch(e=>ok&&set({loading:false,data:null,error:e.message}))
    return()=>{ok=false}},deps)
  return s
}
