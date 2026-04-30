document.addEventListener('click',e=>{
  const sb=document.getElementById('sidebar');
  const btn=document.querySelector('.menu-btn');
  if(sb&&sb.classList.contains('open')&&!sb.contains(e.target)&&btn&&!btn.contains(e.target))
    sb.classList.remove('open');
});
