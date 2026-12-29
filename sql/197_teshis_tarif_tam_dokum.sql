-- 197_teshis_tarif_tam_dokum.sql
-- SALT OKUNUR teshis (hicbir sey degistirmez). 29 Aralik 2026.
-- Kutuphanedeki (isletme_id bos) HER tarif icin bir satir: malzemeler + gramlar, asamalar, talimat.
-- Amac (Bahri: "gecmisteki sorunlari cozmeye devam edelim"): tarif sayisini dogrulamak; ayni / cok benzer
-- tarifleri, suyu eksik tarifleri, dusuk porsiyonlari ve pismeyecek kuru bakliyati tek dokumden bulmak.
-- ONEMLI: SQL Editor'de satir siniri "No limit" olmali; sonucu CSV olarak indir.

select
  r.ad,
  mk.sira                                              as grup,
  r.kategori,
  r.bolge,
  coalesce(r.mevsim_etiketi, 'yil_boyunca')            as mevsim,
  array_to_string(coalesce(r.ozel_etiketler, '{}'), '|') as etiketler,
  r.porsiyon_sayisi,
  (select round(sum(rm.miktar_gram)::numeric, 1)
     from public.recete_malzemeleri rm where rm.recete_id = r.id)                      as toplam_gram,
  (select string_agg(m.ad || ':' || round(rm.miktar_gram::numeric, 2)
                     || case when m.fire_orani is null then ':fire_bos' else '' end, ' | ' order by m.ad)
     from public.recete_malzemeleri rm join public.malzemeler m on m.id = rm.malzeme_id
    where rm.recete_id = r.id)                                                         as malzemeler,
  (select string_agg(a.sira || ') ' || a.ad || ' [' || round(a.sure_dakika::numeric, 0) || ' dk'
                     || case when a.isil_islem_mi
                             then ', ' || coalesce(a.enerji_kaynagi, '?') || ' '
                                  || coalesce(round(a.hedef_sicaklik::numeric, 0)::text, '?') || 'C'
                             else '' end
                     || ']: ' || coalesce((
                          select string_agg(m2.ad, ', ' order by m2.ad)
                            from public.asama_malzemeleri am
                            join public.recete_malzemeleri rm2 on rm2.id = am.recete_malzeme_id
                            join public.malzemeler m2 on m2.id = rm2.malzeme_id
                           where am.asama_id = a.id), '-'), ' || ' order by a.sira)
     from public.recete_asamalari a where a.recete_id = r.id)                          as asamalar,
  r.hazirlik_talimati                                                                  as talimat
from public.receteler r
left join public.mutfak_kategorileri mk on mk.id = r.mutfak_kategori_id
where r.isletme_id is null
order by r.ad;
