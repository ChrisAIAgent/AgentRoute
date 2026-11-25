import {useEffect, useState} from 'react';

const chinese: Record<string, string> = {
  Projects: '项目', Stops: '停点', Drivers: '司机', Timeline: '时间线', Plan: '分单', Settings: '设置', Upload: '上传',
  'Upload stops': '上传停点', 'Upload drivers': '上传司机表',
};

export function useLanguage() {
  const [language,setLanguage] = useState(localStorage.getItem('chrisdispatch.language') || 'en');
  useEffect(() => {
    const change = () => setLanguage(localStorage.getItem('chrisdispatch.language') || 'en');
    window.addEventListener('dispatch-language', change);
    return () => window.removeEventListener('dispatch-language', change);
  }, []);
  return (text: string) => language === 'zh' ? chinese[text] || text : text;
}
