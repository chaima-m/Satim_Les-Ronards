import { motion, useReducedMotion } from 'framer-motion'

/** The supplied transparent SATIM asset, used without edits or text substitutes. */
export default function Brand({ small = false }: { small?: boolean }) {
  return <div className={`brand ${small ? 'brand-small' : ''}`}>
    <Logo small={small}/>
  </div>
}

function Logo({ small }: { small: boolean }) {
  const reduceMotion = useReducedMotion()
  return <motion.img
    className={`satim-logo ${small ? 'satim-logo-small' : ''}`}
    src="/images/satim-logo.png"
    alt="SATIM logo"
    initial={reduceMotion ? false : { opacity: 0, y: 4 }}
    animate={{ opacity: 1, y: 0 }}
    whileHover={reduceMotion ? undefined : { y: -1, scale: 1.01 }}
    transition={{ duration: .42, ease: 'easeOut' }}
  />
}
