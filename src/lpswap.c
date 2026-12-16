/* lpswap: minimal editor for Android "super" (liblp v10) partition tables, for phones WITHOUT A/B slots.
 *   info    SUPER                        show table and largest free region
 *   size    SUPER PART                   bytes in partition
 *   has     SUPER PART                   exit 0 if it exists
 *   find    SUPER BYTES                  offset of a free region (1 MiB aligned)
 *   copy    SUPER PART OFFSET BYTES      copy first BYTES of PART to free OFFSET, then verify
 *   write   SUPER FILE OFFSET BYTES      copy FILE to free OFFSET, then verify
 *   dump    SUPER PART BYTES             write PART to stdout
 *   map     SUPER OFFSET BYTES           device that shows only this free region; prints its name
 *   mapro   SUPER PART                   same, read-only, for a partition in one piece (exit 3 if it is not)
 *   unmap   DEV
 *   switch  SUPER PART OFFSET BYTES OLD  PART -> new region; previous data kept as partition OLD
 *   restore SUPER PART OLD               PART -> data of OLD; OLD removed
 *   remove  SUPER PART                   forget PART (its space becomes free)
 * Only the table is changed by switch/restore. The backup copy is written and verified before the primary. */
#define _GNU_SOURCE
#define _FILE_OFFSET_BITS 64
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stddef.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <linux/fs.h>
#include <linux/dm-ioctl.h>
#include <sys/sysmacros.h>
typedef uint8_t u8; typedef uint32_t u32; typedef uint64_t u64; typedef uint16_t u16;
#define DIE(...) do{fprintf(stderr,"lpswap: " __VA_ARGS__);fputc('\n',stderr);exit(1);}while(0)
/* --- sha256 --- */
static const u32 K[64]={0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
#define R(x,n) ((x)>>(n)|(x)<<(32-(n)))
static void blk(u32*h,const u8*p){u32 w[64],a,b,c,d,e,f,g,j;int i;for(i=0;i<16;i++)w[i]=(u32)p[4*i]<<24|p[4*i+1]<<16|p[4*i+2]<<8|p[4*i+3];for(;i<64;i++)w[i]=w[i-16]+w[i-7]+(R(w[i-15],7)^R(w[i-15],18)^w[i-15]>>3)+(R(w[i-2],17)^R(w[i-2],19)^w[i-2]>>10);a=h[0];b=h[1];c=h[2];d=h[3];e=h[4];f=h[5];g=h[6];j=h[7];for(i=0;i<64;i++){u32 t=j+(R(e,6)^R(e,11)^R(e,25))+((e&f)^(~e&g))+K[i]+w[i],s=(R(a,2)^R(a,13)^R(a,22))+((a&b)^(a&c)^(b&c));j=g;g=f;f=e;e=d+t;d=c;c=b;b=a;a=t+s;}h[0]+=a;h[1]+=b;h[2]+=c;h[3]+=d;h[4]+=e;h[5]+=f;h[6]+=g;h[7]+=j;}
static void sha(const u8*p,size_t n,u8*o){u32 h[8]={0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};size_t i;for(i=0;i+64<=n;i+=64)blk(h,p+i);u8 t[128]={0};size_t r=n-i;memcpy(t,p+i,r);t[r]=0x80;size_t l=r<56?64:128;u64 b=(u64)n*8;for(int k=0;k<8;k++)t[l-1-k]=b>>(8*k);blk(h,t);if(l==128)blk(h,t+64);for(int k=0;k<32;k++)o[k]=h[k/4]>>(24-8*(k%4));}
/* --- on-disk format --- */
#pragma pack(push,1)
typedef struct{u32 magic,size;u8 sum[32];u32 max,slots,lbs;}Geo;
typedef struct{u32 off,num,esz;}Desc;
typedef struct{u32 magic;u16 major,minor;u32 hsize;u8 hsum[32];u32 tsize;u8 tsum[32];Desc part,ext,grp,dev;}Hdr;
typedef struct{char name[36];u32 attr,first,num,group;}Part;
typedef struct{u64 sectors;u32 type;u64 data;u32 src;}Ext;
typedef struct{char name[36];u32 flags;u64 max;}Grp;
typedef struct{u64 first;u32 align,aoff;u64 size;char name[36];u32 flags;}Dev;
#pragma pack(pop)
#define MAXP 64
#define MAXE 512
static int fd; static Geo geo; static Hdr H; static u8 raw[65536*4]; static Part P[MAXP]; static Ext E[MAXE]; static Grp G[MAXP]; static Dev D; static u32 np,ne,ng; static u8 hext[4096];
static void rd(void*b,size_t n,u64 o){u8*p=b;while(n){ssize_t r=pread64(fd,p,n,o);if(r<=0)DIE("read error at %llu: %s",(unsigned long long)o,strerror(errno));p+=r;o+=r;n-=r;}}
static void wr(const void*b,size_t n,u64 o){const u8*p=b;while(n){ssize_t r=pwrite64(fd,p,n,o);if(r<=0)DIE("write error at %llu: %s",(unsigned long long)o,strerror(errno));p+=r;o+=r;n-=r;}}
static u64 moff(u32 slot,int backup){return 12288+(u64)geo.max*(slot+(backup?geo.slots:0));}
/* returns 0 if a valid table is at offset o; raw receives it */
static int check(u64 o){Hdr h;u8 s[32];rd(raw,geo.max,o);memcpy(&h,raw,sizeof h);if(h.magic!=0x414C5030||h.major!=10||h.hsize<sizeof h||h.hsize>4096||h.tsize>geo.max-h.hsize)return 1;u8 t[4096];memcpy(t,raw,h.hsize);memset(t+offsetof(Hdr,hsum),0,32);sha(t,h.hsize,s);if(memcmp(s,h.hsum,32))return 2;sha(raw+h.hsize,h.tsize,s);if(memcmp(s,h.tsum,32))return 3;return 0;}
static void load(const char*path,int w){
 fd=open64(path,(w?O_RDWR:O_RDONLY)|O_CLOEXEC);if(fd<0)DIE("cannot open %s: %s",path,strerror(errno));
 int ok=0;for(int i=1;i<=2&&!ok;i++){u8 b[4096],s[32];rd(b,4096,4096*i);memcpy(&geo,b,sizeof geo);if(geo.magic!=0x616c4467||geo.size!=sizeof geo)continue;memset(b+offsetof(Geo,sum),0,32);sha(b,sizeof geo,s);ok=!memcmp(s,geo.sum,32);}
 if(!ok)DIE("not a super partition");if(geo.max>sizeof raw||geo.max<4096||geo.max%4096||geo.slots<1||geo.slots>4)DIE("unsupported geometry");
 if(w&&check(moff(0,1)))DIE("the backup partition table is damaged; not touching anything");
 if(check(moff(0,0))){if(w)DIE("the primary partition table is damaged; not touching anything");if(check(moff(0,1)))DIE("both partition tables are damaged");}
 memcpy(&H,raw,sizeof H);memcpy(hext,raw,H.hsize);u8*t=raw+H.hsize;
 if(H.part.esz!=sizeof(Part)||H.ext.esz!=sizeof(Ext)||H.grp.esz!=sizeof(Grp)||H.dev.esz!=sizeof(Dev)||H.dev.num!=1||H.part.num>MAXP-2||H.ext.num>MAXE-2||H.grp.num>MAXP)DIE("unsupported table layout");
 #define TAB(d,e) if((u64)H.d.off+(u64)H.d.num*H.d.esz>H.tsize)DIE("bad table");memcpy(e,t+H.d.off,(size_t)H.d.num*H.d.esz)
 TAB(part,P);TAB(ext,E);TAB(grp,G);TAB(dev,&D);np=H.part.num;ne=H.ext.num;ng=H.grp.num;
 if(H.hsize>=sizeof(Hdr)+4&&H.minor>=2){u32 f;memcpy(&f,hext+sizeof(Hdr),4);if(f&1)DIE("Virtual A/B phone: not supported");}
 for(u32 i=0;i<np;i++){if((u64)P[i].first+P[i].num>ne||P[i].group>=ng)DIE("bad partition entry");if(!memchr(P[i].name,0,36))DIE("bad name");}
 for(u32 i=0;i<ne;i++)if(E[i].type!=0||E[i].src!=0||E[i].data<D.first||(E[i].data+E[i].sectors)*512>D.size)DIE("unsupported extent");
 struct stat st;u64 sz=0;if(fstat(fd,&st))DIE("stat");if(S_ISBLK(st.st_mode)){if(ioctl(fd,BLKGETSIZE64,&sz))DIE("size");}else sz=st.st_size;if(w&&sz<D.size)DIE("super is smaller than its table says");
}
static int part(const char*n){for(u32 i=0;i<np;i++)if(!strcmp(P[i].name,n))return i;return -1;}
static int need(const char*n){int i=part(n);if(i<0)DIE("no partition %s",n);return i;}
static u64 psize(int i){u64 s=0;for(u32 k=0;k<P[i].num;k++)s+=E[P[i].first+k].sectors;return s*512;}
static int cmpx(const void*a,const void*b){u64 x=((Ext*)a)->data,y=((Ext*)b)->data;return x<y?-1:x>y;}
static u64 gap(u64 want,u64*best){Ext s[MAXE];memcpy(s,E,ne*sizeof(Ext));qsort(s,ne,sizeof(Ext),cmpx);u64 cur=D.first,res=0;*best=0;for(u32 i=0;i<=ne;i++){u64 end=i<ne?s[i].data:D.size/512;u64 a=(cur+2047)/2048*2048;if(end>a&&(end-a)*512>*best)*best=(end-a)*512;if(!res&&end>a&&(end-a)*512>=want)res=a*512;if(i<ne){if(s[i].data<cur)DIE("overlapping extents");cur=s[i].data+s[i].sectors;}}return res;}
static void isfree(u64 o,u64 n){if(o%1048576||n%4096||!n||o/512<D.first||o+n>D.size)DIE("bad region");for(u32 i=0;i<ne;i++)if(o/512<E[i].data+E[i].sectors&&E[i].data<(o+n)/512)DIE("region is in use");}
static u64 num(const char*s){char*e;errno=0;u64 v=strtoull(s,&e,10);if(errno||*e||!*s)DIE("bad number %s",s);return v;}
static void pread_part(int i,u8*b,size_t n,u64 o){for(u32 k=0;k<P[i].num&&n;k++){Ext*x=&E[P[i].first+k];u64 l=x->sectors*512;if(o>=l){o-=l;continue;}size_t c=l-o<n?l-o:n;rd(b,c,x->data*512+o);b+=c;n-=c;o=0;}if(n)DIE("past end of partition");}
static void store(void){ /* rebuild the tables, dropping unused extents, and write slot 0 (and slot 1 when it was the same table) */
 static u8 n[sizeof raw],old0[sizeof raw],cur[sizeof raw];Ext x[MAXE];u32 m=0;for(u32 i=0;i<np;i++){u32 f=m;for(u32 k=0;k<P[i].num;k++)x[m++]=E[P[i].first+k];P[i].first=f;}
 for(u32 i=0;i<ng;i++)if(G[i].max){u64 s=0;for(u32 k=0;k<np;k++)if(P[k].group==i)for(u32 j=0;j<P[k].num;j++)s+=x[P[k].first+j].sectors*512;if(s>G[i].max)DIE("not enough room in partition group %s",G[i].name);}
 memset(n,0,geo.max);u8*t=n+H.hsize;u32 o=0;
 #define PUT(d,e,c) H.d.off=o;H.d.num=c;if(H.hsize+o+(c)*H.d.esz>geo.max)DIE("table full");memcpy(t+o,e,(c)*H.d.esz);o+=(c)*H.d.esz
 PUT(part,P,np);PUT(ext,x,m);PUT(grp,G,ng);PUT(dev,&D,1);H.tsize=o;sha(t,o,H.tsum);memset(H.hsum,0,32);memcpy(n,hext,H.hsize);memcpy(n,&H,sizeof H);sha(n,H.hsize,H.hsum);memcpy(n,&H,sizeof H);
 u32 slots=1;rd(old0,geo.max,moff(0,0));for(u32 s=1;s<geo.slots;s++){if(check(moff(s,0))==0){u32 l=((Hdr*)raw)->hsize+((Hdr*)raw)->tsize;if(!memcmp(raw,old0,l)&&slots==s)slots=s+1;}}
 for(u32 s=slots;s-->0;)for(int b=1;b>=0;b--){wr(n,geo.max,moff(s,b));if(fsync(fd))DIE("fsync: %s",strerror(errno));posix_fadvise64(fd,moff(s,b),geo.max,POSIX_FADV_DONTNEED);rd(cur,geo.max,moff(s,b));if(memcmp(cur,n,geo.max)||check(moff(s,b)))DIE("table did not read back correctly (slot %u copy %d)",s,b);}
}
#define BUF (4<<20)
/* A device-mapper "linear" device that shows ONLY this region (the way Android maps logical partitions):
 * the kernel keeps other tools from reaching anything else in super. One at a time. */
#define DMNAME "adreno6xx_tmp"
static int dmctl(int c,unsigned long cmd,void*buf,size_t n,u32 flags){struct dm_ioctl*d=buf;memset(d,0,sizeof *d);d->version[0]=4;d->data_size=n;d->data_start=sizeof *d;d->flags=flags;strcpy(d->name,DMNAME);return ioctl(c,cmd,d);}
static int dmopen(void){int c=open("/dev/device-mapper",O_RDWR|O_CLOEXEC);if(c<0)c=open("/dev/mapper/control",O_RDWR|O_CLOEXEC);if(c<0)DIE("no device-mapper: %s",strerror(errno));return c;}
static int dmremove(int c){union{struct dm_ioctl d;char b[4096];}u;for(int t=0;t<50;t++){if(!dmctl(c,DM_DEV_REMOVE,&u,sizeof u,0)||errno==ENXIO)return 0;if(errno!=EBUSY)break;usleep(100000);}return -1;}
static void attach(u64 off,u64 n,int ro){
 struct stat st;if(fstat(fd,&st)||!S_ISBLK(st.st_mode))DIE("not a block device");int c=dmopen();if(dmremove(c))DIE("an old temporary device is still in use");
 union{struct dm_ioctl d;char b[4096];}u;u32 f=ro?DM_READONLY_FLAG:0;if(dmctl(c,DM_DEV_CREATE,&u,sizeof u,0))DIE("dm create: %s",strerror(errno));
 #define FAIL(m) do{int e=errno;dmremove(c);DIE(m ": %s",strerror(e));}while(0)
 unsigned mi=minor(u.d.dev);memset(&u,0,sizeof u);struct dm_target_spec*t=(void*)(u.b+sizeof u.d);t->sector_start=0;t->length=n/512;strcpy(t->target_type,"linear");snprintf((char*)(t+1),64,"%u:%u %llu",major(st.st_rdev),minor(st.st_rdev),(unsigned long long)off/512);
 struct dm_ioctl*d=&u.d;d->version[0]=4;d->data_size=sizeof u;d->data_start=sizeof *d;d->flags=f;d->target_count=1;strcpy(d->name,DMNAME);if(ioctl(c,DM_TABLE_LOAD,d))FAIL("dm load");
 if(dmctl(c,DM_DEV_SUSPEND,&u,sizeof u,f))FAIL("dm resume");
 char p[40];int l=-1;snprintf(p,40,"/dev/block/dm-%u",mi);for(int w=0;w<100&&(l=open(p,(ro?O_RDONLY:O_RDWR)|O_CLOEXEC))<0;w++)usleep(50000);if(l<0)FAIL("dm node");
 u64 z=0;int r=-1;struct stat s2;if(fstat(l,&s2)||!S_ISBLK(s2.st_mode)||minor(s2.st_rdev)!=mi||ioctl(l,BLKGETSIZE64,&z)||z!=n||ioctl(l,BLKROGET,&r)||(ro&&!r)){close(l);errno=EINVAL;FAIL("dm check");}
 close(l);puts(p);
}
int main(int c,char**v){
 if(c<3)DIE("usage: see source");const char*a=v[1];
 #define IS(n,k) (!strcmp(a,n)&&c==(k))
 if(IS("unmap",3)){if(dmremove(dmopen()))DIE("temporary device is still in use");return 0;}
 int w=!strcmp(a,"copy")||!strcmp(a,"write")||!strcmp(a,"switch")||!strcmp(a,"restore")||!strcmp(a,"remove")||!strcmp(a,"map");load(v[2],w);
 if(IS("info",3)){for(u32 i=0;i<np;i++){printf("%s %llu",P[i].name,(unsigned long long)psize(i));for(u32 k=0;k<P[i].num;k++)printf(" [%llu+%llu]",(unsigned long long)E[P[i].first+k].data,(unsigned long long)E[P[i].first+k].sectors);puts("");}u64 b;gap(0,&b);printf("largest-free %llu\n",(unsigned long long)b);return 0;}
 if(IS("size",4)){printf("%llu\n",(unsigned long long)psize(need(v[3])));return 0;}
 if(IS("has",4))return part(v[3])<0;
 if(IS("find",4)){u64 b,o=gap(num(v[3]),&b);if(!o)DIE("not enough free space: largest free region is %llu MB",(unsigned long long)b>>20);printf("%llu\n",(unsigned long long)o);return 0;}
 if(IS("dump",5)){int i=need(v[3]);u64 n=num(v[4]);if(n>psize(i))DIE("too large");u8*b=malloc(BUF);for(u64 o=0;o<n;){size_t k=n-o<BUF?n-o:BUF;pread_part(i,b,k,o);for(size_t z=0;z<k;){ssize_t r=write(1,b+z,k-z);if(r<=0)DIE("write: %s",strerror(errno));z+=r;}o+=k;}return 0;}
 if(IS("copy",6)){int i=need(v[3]);u64 off=num(v[4]),n=num(v[5]);isfree(off,n);if(n>psize(i))DIE("too large");u8*b=malloc(BUF),*q=malloc(BUF);for(u64 o=0;o<n;){size_t k=n-o<BUF?n-o:BUF;pread_part(i,b,k,o);wr(b,k,off+o);o+=k;}if(fsync(fd))DIE("fsync");posix_fadvise64(fd,off,n,POSIX_FADV_DONTNEED);for(u64 o=0;o<n;){size_t k=n-o<BUF?n-o:BUF;pread_part(i,b,k,o);rd(q,k,off+o);if(memcmp(b,q,k))DIE("copy differs at %llu",(unsigned long long)o);o+=k;}return 0;}
 if(IS("write",6)){u64 off=num(v[4]),n=num(v[5]);isfree(off,n);struct stat st;int in=open(v[3],O_RDONLY|O_CLOEXEC);if(in<0||fstat(in,&st)||(u64)st.st_size!=n)DIE("bad file %s",v[3]);u8*b=malloc(BUF),*q=malloc(BUF);int sf=fd;
  for(int pass=0;pass<2;pass++){for(u64 o=0;o<n;){size_t k=n-o<BUF?n-o:BUF;fd=in;rd(b,k,o);fd=sf;if(!pass)wr(b,k,off+o);else{rd(q,k,off+o);if(memcmp(b,q,k))DIE("write differs at %llu",(unsigned long long)o);}o+=k;}if(!pass){if(fsync(fd))DIE("fsync: %s",strerror(errno));posix_fadvise64(fd,off,n,POSIX_FADV_DONTNEED);}}return 0;}
 if(IS("map",5)){u64 off=num(v[3]),n=num(v[4]);isfree(off,n);attach(off,n,0);return 0;}
 if(IS("mapro",4)){int i=need(v[3]);if(P[i].num!=1)return 3;attach(E[P[i].first].data*512,psize(i),1);return 0;}
 if(IS("switch",7)){int i=need(v[3]);u64 off=num(v[4]),n=num(v[5]);const char*old=v[6];if(part(old)>=0)DIE("%s already exists",old);if(strlen(old)>35||!*old)DIE("bad name");isfree(off,n);if(ne+1>MAXE||np+1>MAXP)DIE("table full");P[np]=P[i];memset(P[np].name,0,36);strcpy(P[np].name,old);np++;E[ne]=(Ext){n/512,0,off/512,0};P[i].first=ne;P[i].num=1;ne++;store();return 0;}
 if(IS("restore",5)){int i=need(v[3]),j=need(v[4]);if(i==j)DIE("same partition");P[i].first=P[j].first;P[i].num=P[j].num;memmove(&P[j],&P[j+1],(np-j-1)*sizeof(Part));np--;store();return 0;}
 if(IS("remove",4)){int j=need(v[3]);if(!strcmp(v[3],"vendor")||!strcmp(v[3],"system")||!strcmp(v[3],"product")||!strcmp(v[3],"system_ext")||!strcmp(v[3],"odm"))DIE("refusing to remove %s",v[3]);memmove(&P[j],&P[j+1],(np-j-1)*sizeof(Part));np--;store();return 0;}
 DIE("bad command");
}
