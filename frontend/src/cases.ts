export const cases = [
  {
    name: '头戴式无线耳机',
    category: '数码',
    mood: '落日岩境',
    color: '#f15e22',
    desc: '橘色头戴式耳机，柔软耳垫和银色连接件。暖色落日与岩石背景，突出材质与轮廓。',
    row: 0,
    file: 'showcase',
  },
  {
    name: '琥珀香水',
    category: '美妆',
    mood: '午后光影',
    color: '#bd772d',
    desc: '琥珀色方形香水瓶，黑色瓶盖。暖色石台、橄榄叶和斑驳日光。',
    row: 1,
    file: 'showcase',
  },
  {
    name: '轻量跑鞋',
    category: '运动',
    mood: '晴空跃动',
    color: '#3678ac',
    desc: '米白色运动鞋搭配蓝色鞋带。阳光、云层与清澈蓝天，展现轻盈感。',
    row: 0,
    file: 'collection',
  },
  {
    name: '随行保温杯',
    category: '户外',
    mood: '森林溪流',
    color: '#667c43',
    desc: '鼠尾草绿色随行杯，杯盖带提环。背景为林间溪流，突出清新户外氛围。',
    row: 2,
    file: 'showcase',
  },
  {
    name: '蘑菇台灯',
    category: '家居',
    mood: '复古暖调',
    color: '#a52b20',
    desc: '红色蘑菇造型小台灯。放在有午后日光的暖色居室与木质桌面上。',
    row: 1,
    file: 'collection',
  },
  {
    name: '手提包',
    category: '箱包',
    mood: '柔雾花园',
    color: '#db9a9a',
    desc: '浅粉色小号手提包，配金色锁扣。以玫瑰花朵和绸缎营造柔和氛围。',
    row: 2,
    file: 'collection',
  },
  {
    name: '象牙白针织开衫',
    category: '女装',
    mood: '暖阳日常',
    color: '#ba8a5c',
    desc: '象牙白针织开衫，V 领和深色纽扣，暖色建筑外墙背景，柔和日光。',
    row: 0,
    file: 'fashion',
  },
  {
    name: '机能户外风衣',
    category: '男装',
    mood: '山野户外',
    color: '#58684c',
    desc: '橄榄绿色连帽外套，利落拉链，山湖背景与自然光。',
    row: 1,
    file: 'fashion',
  },
  {
    name: '橘色裹身裙',
    category: '女装',
    mood: '海岸假日',
    color: '#cc5124',
    desc: '橘红色系带连衣裙，裙摆轻盈。海边露台与鲜花。',
    row: 2,
    file: 'fashion',
  },
]
function source(i: number) {
  return import.meta.env.BASE_URL + cases[i].file + '.png'
}
export function tile(i: number, column: number) {
  return {
    backgroundImage: 'url("' + source(i) + '")',
    backgroundPosition: column * 50 + '% ' + cases[i].row * 50 + '%',
    backgroundSize: '301% 301%',
  }
}
// Extract one square sample from the local contact sheet for the ordinary upload path.
export async function sampleFile(i: number, column = 0) {
  const image = new Image()
  image.src = source(i)
  await image.decode()
  const canvas = document.createElement('canvas'),
    w = Math.floor(image.naturalWidth / 3)
  canvas.width = canvas.height = w - 4
  canvas
    .getContext('2d')!
    .drawImage(image, w * column + 2, w * cases[i].row + 2, w - 4, w - 4, 0, 0, w - 4, w - 4)
  const blob = await new Promise<Blob>((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('无法加载案例原图'))), 'image/png'),
  )
  return new File([blob], cases[i].name + (column ? '参考' + column : '') + '.png', {
    type: 'image/png',
  })
}
